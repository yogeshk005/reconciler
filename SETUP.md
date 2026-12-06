# Problem A — The Reconciler

## Run

Requires Python 3.9+ and its standard library only. No internet access or package installation is required.

```sh
chmod +x run.sh
./run.sh register_a.csv register_b.csv matches.csv
```

The output has no header and contains one `a_record_id,b_record_id` pair per line. Candidate generation uses normalized names, mirrored registry references, distinctive tokens, prefixes, and character trigrams. Scoring combines name similarity with jurisdiction, city, address, date, and registry evidence. Runtime was measured at about 63 seconds for the supplied 50,000-row files on this project environment; the final conservative run was faster in the validation pass.

`claims.json` reports a provisional estimate measured only against the supplied `sample_key.csv`; it is not an independent test-set result and should not be treated as a guaranteed score.
