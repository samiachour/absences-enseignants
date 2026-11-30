from __future__ import annotations

from io import BytesIO
import re

import pandas as pd
import streamlit as st


TEACHER_COLUMN = "Nom et Prénom Enseignant"
ABSENCE_COLUMN = "Abscence"
RESULT_COLUMNS = [
    TEACHER_COLUMN,
    "Matière",
    "Groupe TP",
    "Difference_Non_Justifiee",
    "Nombre_de_AC",
]
DETAIL_COLUMNS = [
    "Enseignant",
    "Jour",
    "Séance",
    "Feuille",
    "Absence",
    "Matière",
    "Groupe TP",
]


def _find_column(columns: pd.Index, fragment: str) -> str | None:
    return next(
        (
            column
            for column in columns
            if isinstance(column, str) and fragment in column.casefold()
        ),
        None,
    )


def process_sheet(
    source: pd.DataFrame, sheet_name: str
) -> tuple[pd.DataFrame | None, pd.DataFrame | None, str | None]:
    """Apply the absence aggregation to one worksheet using the source script's layout."""
    if source.shape[0] < 3:
        return None, None, "Feuille ignorée : moins de trois lignes."

    data = source.iloc[2:].reset_index(drop=True)
    data.columns = data.iloc[0]
    data = data.iloc[1:].reset_index(drop=True)
    data = data.drop(columns=["Heure du Début", "Heure de Fin"], errors="ignore")

    # Le script source retire la première ligne après avoir reconstruit l'en-tête.
    if not data.empty:
        data = data.drop(index=0).reset_index(drop=True)

    for column in ("Jour", "Semestre", "Séance"):
        if column in data.columns:
            data[column] = data[column].ffill()

    subject_column = _find_column(data.columns, "mati") or "Matière"
    group_column = _find_column(data.columns, "group") or "Groupe TP"
    required = [TEACHER_COLUMN, ABSENCE_COLUMN, subject_column, group_column]
    missing = [column for column in required if column not in data.columns]
    if missing:
        return (
            None,
            None,
            f"Feuille ignorée : colonnes indispensables absentes ({', '.join(missing)}).",
        )

    data[subject_column] = data[subject_column].fillna("Inconnu").astype(str).str.strip()
    data[group_column] = data[group_column].fillna("Inconnu").astype(str).str.strip()
    data = data.dropna(subset=[TEACHER_COLUMN])
    data[TEACHER_COLUMN] = data[TEACHER_COLUMN].astype(str).str.strip()
    data = data[data[TEACHER_COLUMN] != ""].copy()

    keys = [TEACHER_COLUMN, subject_column, group_column]
    absence = data[ABSENCE_COLUMN].fillna("").astype(str).str.strip().str.upper()
    absent_rows = data.loc[absence.isin(["OUI", "AC"])].copy()
    details = pd.DataFrame(index=absent_rows.index)
    details["Enseignant"] = absent_rows[TEACHER_COLUMN]
    details["Jour"] = absent_rows["Jour"] if "Jour" in absent_rows else pd.NA
    details["Séance"] = absent_rows["Séance"] if "Séance" in absent_rows else pd.NA
    details["Feuille"] = sheet_name
    details["Absence"] = absence.loc[absent_rows.index]
    details["Matière"] = absent_rows[subject_column]
    details["Groupe TP"] = absent_rows[group_column]
    details = details[DETAIL_COLUMNS].reset_index(drop=True)

    data["_est_oui"] = absence.eq("OUI").astype(int)
    data["_est_ac"] = absence.eq("AC").astype(int)

    absence_totals = (
        data.groupby(keys, dropna=False)
        .agg(Nombre_de_Oui=("_est_oui", "sum"), Nombre_de_AC=("_est_ac", "sum"))
        .reset_index()
    )

    justification_column = _find_column(data.columns, "justif")
    make_up_column = _find_column(data.columns, "rattrap")
    if justification_column and make_up_column:
        justification_count = (
            data[justification_column]
            .astype("string")
            .str.strip()
            .replace("", pd.NA)
        )
        make_up_count = (
            data[make_up_column].astype("string").str.strip().replace("", pd.NA)
        )
        data["_justifie"] = justification_count.notna().astype(int)
        data["_rattrapage"] = make_up_count.notna().astype(int)
        justifications = (
            data.groupby(keys, dropna=False)
            .agg(
                Nombre_Justifie=("_justifie", "sum"),
                Nombre_Rattrapage=("_rattrapage", "sum"),
            )
            .reset_index()
        )
        justifications["Total_Justifie_Rattrapage"] = (
            justifications["Nombre_Justifie"] + justifications["Nombre_Rattrapage"]
        )
    else:
        justifications = pd.DataFrame(
            columns=keys + ["Total_Justifie_Rattrapage"]
        )

    result = absence_totals.merge(justifications, on=keys, how="outer").fillna(0)
    if "Total_Justifie_Rattrapage" not in result.columns:
        result["Total_Justifie_Rattrapage"] = 0
    result["Difference_Non_Justifiee"] = (
        result["Nombre_de_Oui"] - result["Total_Justifie_Rattrapage"]
    )
    result = result[
        keys + ["Difference_Non_Justifiee", "Nombre_de_AC"]
    ].rename(columns={subject_column: "Matière", group_column: "Groupe TP"})
    return result[RESULT_COLUMNS], details, None


def _excel_sheet_name(name: str, used_names: set[str]) -> str:
    clean_name = re.sub(r"[\[\]:*?/\\]", "_", name).strip("'") or "Feuille"
    base_name = clean_name[:31]
    candidate = base_name
    suffix = 2
    while candidate.casefold() in used_names:
        suffix_text = f"_{suffix}"
        candidate = f"{base_name[: 31 - len(suffix_text)]}{suffix_text}"
        suffix += 1
    used_names.add(candidate.casefold())
    return candidate


def cumulative_by_teacher(combined: pd.DataFrame) -> pd.DataFrame:
    return (
        combined.groupby(TEACHER_COLUMN, as_index=False)
        .agg(
            Difference_Non_Justifiee=("Difference_Non_Justifiee", "sum"),
            Nombre_de_AC=("Nombre_de_AC", "sum"),
        )
        .sort_values(TEACHER_COLUMN)
        .reset_index(drop=True)
    )


def build_workbook(
    results: dict[str, pd.DataFrame],
    combined: pd.DataFrame,
    details: pd.DataFrame,
    teacher_totals: pd.DataFrame,
) -> bytes:
    buffer = BytesIO()
    used_names = {"synthèse", "détails absences", "cumul enseignants"}
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for sheet_name, result in results.items():
            output_name = _excel_sheet_name(f"Résultat - {sheet_name}", used_names)
            result.to_excel(writer, sheet_name=output_name, index=False)
        combined.to_excel(writer, sheet_name="Synthèse", index=False)
        details.to_excel(writer, sheet_name="Détails absences", index=False)
        teacher_totals.to_excel(writer, sheet_name="Cumul enseignants", index=False)
    return buffer.getvalue()


def build_table_workbook(dataframe: pd.DataFrame, sheet_name: str) -> bytes:
    buffer = BytesIO()
    safe_sheet_name = _excel_sheet_name(sheet_name, set())
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        dataframe.to_excel(writer, sheet_name=safe_sheet_name, index=False)
    return buffer.getvalue()


def _safe_download_filename(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "export"


st.set_page_config(page_title="Traitement des absences", page_icon="📊", layout="wide")
st.title("Traitement des absences des enseignants")
st.write(
    "Importez un classeur Excel : chaque feuille est traitée séparément, "
    "puis les résultats sont réunis dans une synthèse téléchargeable. "
    "Chaque tableau peut aussi être téléchargé séparément."
)
st.info(
    "Le traitement utilise les colonnes « Nom et Prénom Enseignant » et "
    "« Abscence » (valeurs « OUI » et « AC »), ainsi que les colonnes de matière, "
    "groupe, justificatif et rattrapage lorsqu'elles sont présentes."
)

uploaded_file = st.file_uploader(
    "Choisir un fichier Excel (.xlsx ou .xlsm)",
    type=["xlsx", "xlsm"],
)

if uploaded_file is not None:
    try:
        excel_file = pd.ExcelFile(BytesIO(uploaded_file.getvalue()))
    except Exception as exc:
        st.error(f"Impossible d'ouvrir ce fichier Excel : {exc}")
    else:
        st.success(f"{len(excel_file.sheet_names)} feuille(s) détectée(s).")
        with st.expander("Feuilles détectées"):
            st.write(excel_file.sheet_names)

        results: dict[str, pd.DataFrame] = {}
        sheet_details: list[pd.DataFrame] = []
        errors: dict[str, str] = {}
        progress = st.progress(0, text="Traitement des feuilles…")
        for index, sheet_name in enumerate(excel_file.sheet_names):
            try:
                sheet = pd.read_excel(excel_file, sheet_name=sheet_name)
                result, details, message = process_sheet(sheet, sheet_name)
                if message:
                    errors[sheet_name] = message
                elif result is not None:
                    results[sheet_name] = result
                    if details is not None:
                        sheet_details.append(details)
            except Exception as exc:
                errors[sheet_name] = f"Erreur pendant le traitement : {exc}"
            progress.progress(
                (index + 1) / len(excel_file.sheet_names),
                text=f"Traitement : {sheet_name}",
            )
        progress.empty()

        if errors:
            with st.expander(f"Feuilles non traitées ({len(errors)})", expanded=True):
                for sheet_name, message in errors.items():
                    st.warning(f"**{sheet_name}** — {message}")

        if results:
            all_details = pd.concat(sheet_details, ignore_index=True)
            combined = pd.concat(
                [
                    result.assign(Feuille=sheet_name)
                    for sheet_name, result in results.items()
                ],
                ignore_index=True,
            )
            st.subheader("Synthèse de toutes les feuilles")
            st.caption(
                f"{len(results)} feuille(s) traitée(s) · "
                f"{len(combined)} ligne(s) de résultat"
            )
            st.dataframe(combined, use_container_width=True, hide_index=True)
            st.download_button(
                "Télécharger la synthèse Excel",
                data=build_table_workbook(combined, "Synthèse"),
                file_name="synthese_absences.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key="download_synthese",
            )

            teacher_totals = cumulative_by_teacher(combined)
            st.subheader("Cumul par enseignant — toutes les feuilles")
            st.dataframe(teacher_totals, use_container_width=True, hide_index=True)
            st.download_button(
                "Télécharger le cumul Excel",
                data=build_table_workbook(teacher_totals, "Cumul enseignants"),
                file_name="cumul_enseignants.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key="download_cumul_enseignants",
            )

            st.subheader("Détails des absences par enseignant")
            if all_details.empty:
                st.info("Aucune absence marquée « OUI » ou « AC » n'a été trouvée.")
            else:
                teachers = sorted(all_details["Enseignant"].unique().tolist())
                selected_teacher = st.selectbox("Enseignant", teachers)
                teacher_details = all_details[
                    all_details["Enseignant"] == selected_teacher
                ]
                st.caption(f"{len(teacher_details)} absence(s) pour {selected_teacher}")
                st.dataframe(
                    teacher_details,
                    use_container_width=True,
                    hide_index=True,
                )
                st.download_button(
                    "Télécharger les détails Excel",
                    data=build_table_workbook(
                        teacher_details, "Détails absences"
                    ),
                    file_name=(
                        f"{_safe_download_filename(f'absences_{selected_teacher}')}.xlsx"
                    ),
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key="download_details_enseignant",
                )

            tabs = st.tabs(list(results))
            for tab, (sheet_name, result) in zip(tabs, results.items()):
                with tab:
                    st.caption(f"{len(result)} ligne(s)")
                    st.dataframe(result, use_container_width=True, hide_index=True)
                    st.download_button(
                        "Télécharger cette feuille en Excel",
                        data=build_table_workbook(result, sheet_name),
                        file_name=(
                            f"{_safe_download_filename(f'resultat_{sheet_name}')}.xlsx"
                        ),
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        key=f"download_feuille_{sheet_name}",
                    )

            workbook = build_workbook(results, combined, all_details, teacher_totals)
            st.download_button(
                "Télécharger les résultats Excel",
                data=workbook,
                file_name="resultat_absences.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                type="primary",
            )
        elif not errors:
            st.warning("Le classeur ne contient aucune feuille à traiter.")
        else:
            st.error("Aucune feuille n'a pu être traitée.")
