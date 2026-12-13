#!/usr/bin/env bash
# Build the static site in site/: Culprit's Python files for the in-browser app,
# the sample traces, and a report for each sample made by the real CLI.
set -euo pipefail
cd "$(dirname "$0")/.."
rm -rf site/py site/samples site/reports
mkdir -p site/py/culprit site/samples site/reports
cp host/culprit/*.py site/py/culprit/
cp samples/*.txt.gz site/samples/
for s in hog inversion logblock mutex mutexfix none; do
  ./culprit analyze "samples/motor-$s.txt.gz" --events 101 --deadline 700us \
    --html "site/reports/motor-$s.html" > "site/reports/motor-$s.txt"
done
./culprit analyze samples/relay-inheritance-off.txt.gz --thread driver --wait-on carlink --deadline 2ms \
  --html site/reports/relay-inheritance-off.html > site/reports/relay-inheritance-off.txt
./culprit compare samples/motor-inversion.txt.gz samples/motor-none.txt.gz --events 101 --deadline 700us \
  > site/reports/compare-inversion-none.txt
echo "site built"
