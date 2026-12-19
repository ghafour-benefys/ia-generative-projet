# Machine de développement — relevé du 2026-12-19

Relevé fait **avant** toute installation d'Ollama (aucune modification du système à ce stade).

| Élément | Valeur relevée |
|---|---|
| Système | Microsoft Windows 11 Professionnel, version 10.0.26300 (build 26300), 64 bits |
| Processeur | Intel Core i5-1145G7 (11e génération) à 2,60 GHz — 4 cœurs / 8 threads |
| Mémoire installée | 16,0 Go (15,8 Go visibles par Windows) |
| Mémoire libre au moment du relevé | **1,5 Go** (navigateur, IDE, WSL et une base Oracle sont ouverts) |
| Fichier d'échange | 32 Go alloués, 5,7 Go utilisés |
| Disque C: | 59,0 Go libres sur 475,2 Go |
| Carte graphique | Intel Iris Xe Graphics (intégrée, mémoire partagée — environ 2 Go déclarés) |
| GPU NVIDIA | **Aucun** : `nvidia-smi` est introuvable |
| Ollama | **Non installé** : `ollama --version` introuvable |
| Service Ollama | **Ne répond pas** sur `http://localhost:11434` |
| winget | Présent, version 1.30.320 |

## Conséquences pour le projet

- Pas de GPU dédié : le modèle tournera **sur le processeur**. L'exigence N3 du document d'architecture
  vise moins de 60 s par réponse sur CPU ; avec 4 cœurs, ce n'est pas garanti pour un modèle 7–8B.
- La machine a 16 Go de mémoire installée : elle entre dans le critère « 16 Go de RAM ou plus » pour un
  modèle 7–8B quantifié Q4 (environ 5 Go en mémoire).
- **Point de vigilance** : seulement 1,5 Go de mémoire était libre lors du relevé. Si les autres
  applications restent ouvertes, le modèle sera en partie chargé dans le fichier d'échange et sera très lent.
  Fermer le navigateur et les applications lourdes avant une démonstration.
- 59 Go libres sur C: : un modèle de 5 Go environ et les 4 Go de l'installation laissent largement plus
  de 15 Go libres.

## Commandes utilisées (PowerShell)

```powershell
Get-CimInstance Win32_OperatingSystem      # version de Windows, mémoire visible et libre
Get-CimInstance Win32_PhysicalMemory       # mémoire installée
Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='C:'"
Get-CimInstance Win32_Processor
Get-CimInstance Win32_VideoController
nvidia-smi                                 # introuvable sur cette machine
ollama --version                           # introuvable avant installation
Invoke-WebRequest http://localhost:11434   # pas de réponse avant installation
```
