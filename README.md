# Company Register Reconciler

An offline command-line tool that identifies likely matching companies across two CSV registers. It normalizes company names and compares jurisdiction, city, address, incorporation date, and registry-reference evidence to produce candidate links.

## Run

Requires Python 3.9 or later. The program uses only the Python standard library; it does not install packages or access the internet.

```sh
./run.sh register_a.csv register_b.csv matches.csv
```

Provide the two input CSVs locally. Each must include these columns: `record_id`, `name`, `jurisdiction`, `city`, `address_line`, `incorporated`, and `registry_ref`. Missing values are allowed. The command writes `matches.csv` at the output path you supply.

The output has no header. Each line contains two comma-separated IDs: the ID from register A followed by its candidate ID from register B.

## Approach

The matcher normalizes punctuation, case, common legal suffixes, and known abbreviations. It builds candidate sets from normalized names, registry references, name tokens, prefixes, and character n-grams, then scores candidates using name similarity and available record fields. It is designed to work on one CPU core without network access.

## Evaluation

Against the supplied `sample_key.csv`, the measured sample-only results are:

| Precision | Recall | F1 |
| ---: | ---: | ---: |
| 0.9130 | 0.8405 | 0.8753 |

These are estimates from the supplied sample, not a guarantee of performance on unseen data. On the supplied 50,000-row register files, a run took about 63 seconds in the development environment; runtime can vary by machine.

See [SETUP.md](SETUP.md) for additional run details and [claims.json](claims.json) for the score claim.
