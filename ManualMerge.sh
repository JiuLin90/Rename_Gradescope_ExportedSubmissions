bash <<'BASH'
student="So"
handles=({A..T})
inputs=()
pages=()

for n in {1..20}; do
    file="${student}_ExitTicket${n}.pdf"
    [[ -f "$file" ]] || continue

    handle="${handles[n-1]}"
    inputs+=("${handle}=$file")
    pages+=("${handle}2")
done

if ((${#inputs[@]})); then
    pdftk "${inputs[@]}" cat "${pages[@]}" \
        output "${student}_AllExitTickets.pdf"
else
    echo "No matching PDF files found."
fi
BASH
