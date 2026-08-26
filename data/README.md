# data/

Generated financial records live here. Nothing in this folder is committed to
Git (see `.gitignore`) because it is fully reproducible from a seed:

```bash
python scripts/generate.py --payments 1000 --seed 42
```

This writes `payments.csv`, `refunds.csv`, `settlements.csv`,
`bank_transactions.csv`, and `ground_truth.json`. The same seed always
produces the same data, so the benchmark numbers in `EVALUATION.md` are
reproducible on any machine.
