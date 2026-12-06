# Problem A — The Reconciler

## Run

Requires Python 3.9+ and its standard library only. No internet access or package installation is required.

```sh
chmod +x run.sh
./run.sh register_a.csv register_b.csv matches.csv
```

The output has no header and contains one `a_record_id,b_record_id` pair per line. The matcher first assigns unique normalized company-core names, then uses indexed name/address/city blocks and field-aware candidate ranking for ambiguous records. It enforces one-to-one links and writes no extra columns.

Evaluate against the supplied labeled sample (Python standard library only):

```sh
python3 evaluate.py sample_key.csv matches.csv claims.json
```

The evaluator scores only A IDs present in `sample_key.csv`. Nonblank B IDs are the expected positive pairs; blank B IDs contribute no positive pair, so any output for that A ID counts as a false positive. It reports TP/FP/FN, precision, recall, and F1, and refreshes `claims.json`. This is an estimate on the provided sample, not an independent or guaranteed hidden-test score. The sample may be used to guide development, but repeatedly tuning against it can overfit its labeled rows.
