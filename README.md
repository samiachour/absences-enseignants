# Traitement des absences

Application Streamlit qui traite toutes les feuilles d'un classeur Excel selon
les règles du script fourni. Les résultats sont affichés par feuille, en synthèse,
et sous forme de cumul par enseignant sur l'ensemble des feuilles. L'application
permet aussi de sélectionner un enseignant pour afficher ses absences avec le
jour, la séance et la feuille. Chaque tableau affiché peut être téléchargé
individuellement en Excel. Le classeur global contient la synthèse, les résultats
par feuille, le cumul par enseignant et les détails des absences.

## Lancer l'application

```powershell
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Le classeur doit contenir les colonnes `Nom et Prénom Enseignant` et
`Abscence`. Les valeurs `OUI` et `AC` sont comptées séparément. Les colonnes de
matière, de groupe, de justificatif et de rattrapage servent au regroupement et
au calcul des absences non justifiées.
