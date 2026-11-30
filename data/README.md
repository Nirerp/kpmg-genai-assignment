# Assignment data

`phase_1/` contains examples used to develop and check the Form 283 extraction service. They are not loaded by the app at runtime; the app accepts uploads from the UI or API.

- `phase_1/training/` has the supplied filled development form, a local reference JSON, and an extracted JSON snapshot.
- `phase_1/test/` has two supplied filled forms, the blank template, and an extracted JSON snapshot for `283_ex2.pdf`. Keep these separate from development decisions when evaluating accuracy.
- `phase_1/synthetic/` has two fictional English-filled forms made from the blank template. Each has a reference JSON and an extracted JSON snapshot. Regenerate them with `uv run python -m scripts.generate_english_forms`.

`phase_2/` contains six supplied HTML tables about medical services and health-fund benefits. They are source material for the planned chatbot and are not used by the current extraction app.

The extracted JSON files show results from particular runs, not guaranteed ground truth. Compare predictions with the PDFs or reference JSON before quoting accuracy. Filled forms contain identity and medical fields; review this folder before changing the repository's visibility or sharing it more broadly.

Git ignores new files under `data/` by default. The files already committed here remain tracked; `phase_1/output/` is for local results.
