mkdir -p trimmed &&
for f in ./*.pdf; do
    [ -f "$f" ] || continue
    pdftk "$f" cat 1-r2 output "trimmed/${f##*/}"
done
