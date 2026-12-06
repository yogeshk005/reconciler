# Problem A — The Reconciler

## Run

Requires Python 3.9+ and its standard library only. No internet access or package installation is required.

```sh
chmod +x run.sh
./run.sh register_a.csv register_b.csv matches.csv
```

The output has no header and contains one `a_record_id,b_record_id` pair per line. Candidate generation uses an inverted index over normalized distinctive name tokens and short prefixes; scoring combines name similarity with jurisdiction, city, address, and incorporation-date evidence. A conservative threshold and one-to-one assignment prioritize precision. Runtime depends on candidate-block sizes; it is designed for 50,000 rows per file on one CPU core.

`claims.json` reports a provisional estimate measured only against the supplied `sample_key.csv`; it is not an independent test-set result and should not be treated as a guaranteed score.
