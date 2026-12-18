# PayLink

Bill-payment and wallet backend (CS352 Advanced Software Engineering).

Team: Abdelrahman Fakhry Hussein Mohammed (ID 11422025423119), Mohamed Nasr Zaki Mourad (ID 11422025437075).

| Folder | What it is | Tag |
|---|---|---|
| [`phase1/`](phase1/) | Requirements, design diagrams, Docker and CI foundation | `phase-1` |
| [`phase2/`](phase2/) | Final system: modules, patterns, tests, pipeline, ADRs, report | `final` |

## Run the final system (two commands)

```bash
git clone https://github.com/Abdelrahman-Fakhry-Hussein/paylink.git && cd paylink/phase2
docker compose up -d --build --wait
```

Open http://localhost:8000/docs. More details: [`phase2/README.md`](phase2/README.md).
How each part works: [`phase2/EXPLANATION.md`](phase2/EXPLANATION.md).

The pipeline is `.github/workflows/ci.yml` (GitHub reads workflows only from the repository root).
It runs inside `phase2/`.
