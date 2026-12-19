#!/usr/bin/env bash
# Combine page 2 of every exit ticket into one PDF per student.
# Requires Bash, GNU coreutils and pdftk (Ubuntu/Linux).
# Usage: bash merge_all_exit_tickets.sh [input_folder] [output_folder]
# Defaults: current folder, then input_folder/combined_exit_tickets.
# Only files directly inside input_folder are scanned.

set -u -o pipefail

if [[ ${1:-} == --help || ${1:-} == -h ]]; then
    printf 'Usage: bash %s [input_folder] [output_folder]\n' "${0##*/}"
    printf 'Merge page 2 of Lastname_Firstname_ExitTicketNUMBER.pdf for every student.\n'
    printf 'The default output folder is input_folder/combined_exit_tickets.\n'
    exit 0
fi

if (($# > 2)); then
    printf 'Expected at most two folder arguments. Use --help for usage.\n' >&2
    exit 2
fi

if ! command -v pdftk >/dev/null 2>&1; then
    printf 'pdftk is required. On Ubuntu, install it with: sudo apt install pdftk-java\n' >&2
    exit 2
fi

input_folder=${1:-.}
if ! input_folder=$(cd -- "$input_folder" && pwd -P); then
    printf 'Cannot open the input folder.\n' >&2
    exit 2
fi

output_folder=${2:-"$input_folder/combined_exit_tickets"}
if ! mkdir -p -- "$output_folder"; then
    exit 2
fi
if ! output_folder=$(cd -- "$output_folder" && pwd -P); then
    exit 2
fi

# Staging on the same filesystem lets each completed PDF replace its output
# atomically. A failed student keeps any previously completed output.
work_dir=$(mktemp -d "$output_folder/.exit_ticket_work.XXXXXX") || exit 2
trap 'rm -rf -- "$work_dir"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

declare -A group_ids=()
students=()

for file in "$input_folder"/*; do
    [[ -f $file ]] || continue
    filename=${file##*/}
    if [[ $filename =~ ^(.+_.+)_ExitTicket([0-9]+)\.[pP][dD][fF]$ ]]; then
        student=${BASH_REMATCH[1]}
        if [[ ! ${group_ids["$student"]+present} ]]; then
            group_ids["$student"]=${#students[@]}
            students+=("$student")
        fi
        group_id=${group_ids["$student"]}
        printf '%s\0' "$file" >> "$work_dir/$group_id.files" || exit 2
    fi
done

if ((${#students[@]} == 0)); then
    printf 'No files matching Lastname_Firstname_ExitTicketNUMBER.pdf were found in %s.\n' "$input_folder" >&2
    exit 1
fi

succeeded=0
failed=0

for group_id in "${!students[@]}"; do
    student=${students[group_id]}
    # Version sorting handles ticket 2 before ticket 10 and permits leading zeros.
    sort -zV -- "$work_dir/$group_id.files" > "$work_dir/$group_id.sorted" || exit 2
    mapfile -d '' -t files < "$work_dir/$group_id.sorted"
    pages=()
    student_failed=0

    for index in "${!files[@]}"; do
        page="$work_dir/page_${group_id}_${index}.pdf"
        if ! pdftk "${files[index]}" cat 2 output "$page" dont_ask > "$work_dir/pdftk.log" 2>&1; then
            printf 'Failed for %s while extracting page 2 from %s.\n' "$student" "${files[index]}" >&2
            cat "$work_dir/pdftk.log" >&2
            student_failed=1
            break
        fi
        pages+=("$page")
    done

    if ((student_failed)); then
        failed=$((failed + 1))
        continue
    fi

    merged="$work_dir/merged_$group_id.pdf"
    destination="$output_folder/${student}_AllExitTickets.pdf"

    if ! pdftk "${pages[@]}" cat output "$merged" dont_ask > "$work_dir/pdftk.log" 2>&1; then
        printf 'Failed to combine the exit tickets for %s.\n' "$student" >&2
        cat "$work_dir/pdftk.log" >&2
        failed=$((failed + 1))
        continue
    fi

    if ! mv -fT -- "$merged" "$destination"; then
        printf 'Failed to save the combined PDF for %s.\n' "$student" >&2
        failed=$((failed + 1))
        continue
    fi

    succeeded=$((succeeded + 1))
    printf 'Created %s (%s tickets).\n' "$destination" "${#pages[@]}"
done

printf 'Finished. Created %s student PDFs; %s students failed.\n' "$succeeded" "$failed"
if ((failed)); then
    exit 1
fi
