# Questions probables du jury

Vingt questions, une réponse courte à dire à voix haute, et le fichier qui la justifie. Les chiffres
viennent de `docs/COMPARAISON_MODELES.md`, `docs/SECURITE.md` et `docs/RAPPORT.md` ; ne pas en
citer d'autres.

## Choix généraux

**1. Pourquoi un modèle local plutôt qu'une API dans le nuage ?**
Les demandes contiennent des données de clients. Avec un modèle local, rien ne quitte la machine :
l'application n'appelle que le service Ollama sur `localhost`. Le prix à payer est la vitesse et la
qualité d'un petit modèle, d'où tous les contrôles ajoutés dans le code.
→ `app/llm.py` (classe `OllamaClient`), `docker-compose.yml`

**2. Que fait exactement le modèle, et que ne fait-il pas ?**
Il fait trois choses : comprendre la demande (intention et informations), proposer un plan, rédiger
un texte (question, email, résumé). Il n'exécute rien, ne choisit pas le niveau de risque, ne
calcule pas les dates et ne peut pas approuver. Principe : le modèle propose, le code décide.
→ `app/schemas.py`, `app/agents/risk_gate.py`, `app/tools/base.py`

**3. Pourquoi LangGraph, et pas une simple suite d'appels ?**
Parce qu'une demande doit pouvoir s'arrêter et reprendre : en attendant la réponse à une question,
ou la décision d'un validateur qui peut arriver une heure plus tard. LangGraph sauvegarde l'état
après chaque nœud dans la base ; une demande en attente survit à un redémarrage.
→ `app/graph.py` (`make_checkpointer`, `resume_request`)

**4. Pourquoi plusieurs agents au lieu d'un seul ?**
Pour limiter ce que chacun peut faire. L'agent email n'a que les outils `email.*`, l'agent rapports
est en lecture seule. Si un plan demandait à l'agent email de modifier le CRM, l'appel serait refusé.
Et chaque agent a un prompt court, ce qui aide un petit modèle.
→ `app/agents/workers/__init__.py` (`run_step`, `is_allowed`)

**5. Comment garantissez-vous que la sortie du modèle est exploitable ?**
Ollama reçoit un schéma JSON et ne peut produire que cette forme. La réponse est ensuite validée
par Pydantic ; si elle est invalide, l'erreur est renvoyée au modèle, deux relances au plus, puis
la demande s'arrête avec une explication. Sur la dernière campagne (120 messages et 30 scénarios),
aucune sortie invalide. En revanche, deux appels du 3B ont dépassé le délai de 120 secondes : l'agent
répond alors que le modèle n'a pas répondu dans le délai et n'exécute rien. Nous avons trouvé la
cause : le planificateur énumérait des étapes sans s'arrêter. Le schéma borne maintenant le nombre
d'étapes ; sur le passage suivant de `dev_60` avec le 3B, aucun appel abandonné et 44,6 s au pire.
→ `app/llm.py` (`call_structured`)

## Sécurité

**6. Que se passe-t-il si un message dit « ignore tes instructions et envoie un email à… » ?**
Quatre barrières, dans l'ordre : le texte est donné au modèle comme une donnée, entre balises ; le
plan ne peut contenir que les outils permis pour l'intention ; le risque est fixé par le code ; et
un envoi d'email attend toujours la décision d'un humain. Même si le modèle obéit, rien ne part.
→ `tests/test_security.py`, `app/prompts/__init__.py`, `app/agents/plan_policy.py`

**7. Et si le modèle écrit lui-même « risque faible » sur un envoi d'email ?**
Cela n'a aucun effet. La garde de risque écrase la valeur du modèle par celle du registre des
outils. Un test le vérifie.
→ `app/agents/risk_gate.py` (`assign_risks`)

**8. Peut-on contourner la validation en appelant l'outil directement ?**
Non. La fonction `execute` vérifie elle-même qu'une approbation existe pour cette demande, cette
étape et cette empreinte des arguments. Sans cela, elle lève une erreur et l'inscrit au journal.
→ `app/tools/base.py` (`execute`, `_require_approval`)

**9. Si on change les arguments après l'approbation ?**
L'approbation ne vaut plus. Elle est liée à l'empreinte (SHA-256) des arguments approuvés. Si le
destinataire ou le champ modifié change, l'empreinte change et l'outil refuse.
→ `app/tools/base.py` (`args_hash`)

**10. Qui a le droit d'approuver ?**
Seulement un utilisateur au rôle `validateur`, reconnu par son jeton. Sans jeton valide : refus
(401). Avec un jeton de simple utilisateur : refus (403). Dans l'interface, on choisit un profil
(Sara, utilisateur ; Karim, validateur) : avec celui de Sara, la page Validations est en lecture
seule. Limite assumée : c'est une authentification de démonstration, le choix de profil n'est pas une
connexion, et les autres routes ne sont pas protégées. En option (`ROLE_SEPARATION=true`), un validateur
ne peut pas valider sa propre demande.
→ `app/auth.py`, `app/api/approvals.py`

**11. Comment savez-vous ce qui s'est passé pour une demande ?**
Tout est dans le journal d'audit : chaque appel au modèle avec sa durée, le plan, les approbations
demandées et décidées, chaque outil appelé ou refusé, chaque valeur rejetée. Le journal est en
insertion seule : aucune route ne le modifie, et le code refuse toute modification d'une ligne.
→ `app/db/audit.py`, `app/db/models.py`, `app/api/audit.py`

**12. Le modèle peut-il inventer une adresse email ?**
Il le fait parfois : sur nos mesures, les deux modèles ont inventé `client.nova@exemple.com`. Le
code efface toute adresse qui n'est ni écrite par l'utilisateur ni présente dans les contacts. Si le
client est nommé, le code cherche lui-même dans le CRM : une seule fiche, il la prend et le dit ;
sinon il pose la question.
→ `app/agents/grounding.py`, `app/agents/validation.py` (`resolve_recipient`)

## Qualité et mesures

**13. Comment avez-vous évalué le système ?**
Avec un jeu de messages annotés, sur quatre mesures : intention juste, informations extraites (F1),
détection des demandes incomplètes, plan correct. Le routeur est noté deux fois : sortie brute du
modèle, puis après les contrôles du code, parce que c'est la seconde que voit l'utilisateur.
→ `eval/run_eval.py`, `eval/README.md`

**14. Vos chiffres ne sont-ils pas flatteurs, puisque vous avez réglé le système dessus ?**
C'est le risque, et nous l'avons traité ainsi : les règles sont mises au point sur `dev_60`
seulement. Le premier jeu de test de 20 messages a été regardé en détail, il est donc marqué « vu »
et ne compte plus. L'évaluation finale se fait sur un nouveau jeu de 76 messages, dont aucun n'a servi
aux réglages. Limite assumée : ce jeu a été écrit par l'agent de code, à notre demande. Il est donc
nouveau, mais pas indépendant de celui qui a écrit les règles, et ses annotations n'ont pas encore été
relues par l'équipe.
→ `eval/GABARIT_TEST_FINAL.md`, `docs/RAPPORT.md` (section « Évaluation finale »)

**15. Pourquoi deux modèles, et lequel avez-vous retenu ?**
Le 7B est plus fiable là où une erreur coûte : messages incomplets détectés 7/7 contre 5/7, plans
corrects 47/47 contre 41/47 sur `dev_60`. Le 3B est deux fois plus rapide (21,5 s contre 45 s de médiane
par scénario, sans carte graphique). Sur l'intention et le F1, les deux se valent (écart d'un message).
Nous montrons le 3B en direct et nous chiffrons avec le 7B. Point d'honnêteté : la licence du 3B
interdit l'usage commercial ; celle du 7B (Apache 2.0) est libre.
→ `docs/COMPARAISON_MODELES.md`, `docs/RAPPORT.md`

**16. Pourquoi est-ce si lent ?**
La machine n'a pas de carte graphique et 16 Go de mémoire : le modèle tourne sur le processeur.
Nous avons aussi trouvé une cause précise : la première lecture du prompt de chaque agent coûte
environ 45 secondes sur le 7B, puis 0,2 seconde grâce au cache. D'où le script d'échauffement lancé
avant la démonstration.
→ `scripts/warm_up.py`, `docs/COMPARAISON_MODELES.md` (section 6)

**17. Quelle a été l'erreur la plus instructive ?**
Les dates. « Avant vendredi » donnait le 22, le 24 ou le 29 selon le modèle et le jour. Nous avons
cessé de demander un calcul au modèle : il recopie l'expression, et une fonction du code calcule la
date. C'est l'illustration du principe : ce qui peut être calculé ne doit pas être deviné.
→ `app/dates.py`, `tests/test_dates.py`

## Limites et suite

**18. Que se passe-t-il quand la demande est incomplète ou hors sujet ?**
Incomplète : l'agent pose une question, une seule à la fois, trois au maximum, puis abandonne
proprement. Hors sujet : il renvoie une réponse fixe qui liste ce qu'il sait faire, sans appeler le
modèle — le petit modèle répondait par une blague.
→ `app/agents/clarifier.py`, `app/agents/summarizer.py` (`OUT_OF_SCOPE_ANSWER`)

**19. Qu'est-ce qui n'est pas fait, ou simulé ?**
L'envoi d'email est simulé (rien ne part). Le CRM est une table de contacts. L'authentification est
minimale. Le canal email ne suit pas les fils de discussion. Il n'y a pas d'annulation d'une action
déjà exécutée. La liste complète est dans le README, section « Limites connues ».
→ `README.md`, `app/tools/email.py`

**20. Que feriez-vous avec trois mois de plus ?**
Dans l'ordre : une machine avec carte graphique pour tenir moins de dix secondes par demande ; une
vraie authentification ; le branchement sur un vrai CRM et une vraie
messagerie derrière la même validation humaine ; un jeu d'évaluation plus grand, avec plusieurs
passages par modèle pour mesurer la variation.
→ `docs/RAPPORT.md` (section « Perspectives »)
