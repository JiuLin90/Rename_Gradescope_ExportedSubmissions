#!/usr/bin/env python3
"""Copy Gradescope PDFs to Lastname_Firstname_QuizNUMBER.pdf.

Requires Python 3.8+ only. No Homebrew, PDFtk, pip, or PDF library.

Download both Export Submissions and Download Grades > CSV from the SAME
Gradescope assignment. Unzip the submissions. Use the CSV's First Name,
Last Name, and Submission ID columns to identify each PDF.

Example (run in the folder containing the PDFs and grades.csv):
    python3 rename_gradescope_quizzes.py --csv grades.csv --label Quiz6

Copies go into a new "renamed" subfolder. Original files are untouched.
All PDF pages, grading annotations, and metadata are copied byte for byte.
Existing identical outputs are skipped; differing files are never overwritten.

Source for Gradescope's ID mapping:
https://guides.gradescope.com/hc/en-us/articles/22239057709453-Exporting-Grades-Evaluations-and-Submissions
"""

import argparse
import csv
import filecmp
from pathlib import Path
import re
import shutil
import sys
import unicodedata


def normalized_key(text):
    """Compare names conservatively for common Mac filesystems."""
    return unicodedata.normalize("NFC", text).casefold()


def header_key(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def filename_part(text):
    text = unicodedata.normalize("NFC", text.strip())
    text = re.sub(r'[\x00-\x1f\x7f<>:"/\\|?*]', "_", text)
    text = re.sub(r"\s+", "_", text).strip(" ._")
    if not text:
        raise ValueError("A student's name or the assignment label is empty.")
    return text


def numeric_id(text):
    text = text.strip()
    if not re.fullmatch(r"[0-9]+", text):
        raise ValueError("Submission ID is not an integer: {!r}".format(text))
    return text.lstrip("0") or "0"


def read_students(csv_path):
    students = []
    missing_submissions = 0
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        headers = reader.fieldnames or []
        columns = {}
        for header in headers:
            key = header_key(header)
            if key in columns:
                raise ValueError("Duplicate CSV column: {!r}".format(header))
            columns[key] = header
        required = ("firstname", "lastname", "submissionid")
        if any(key not in columns for key in required):
            raise ValueError(
                "The CSV must have First Name, Last Name, and Submission ID "
                "columns. Use Review Grades > Download Grades > CSV for this "
                "assignment. Columns found: {}".format(", ".join(headers))
            )
        for row in reader:
            if not any(value for value in row.values()):
                continue
            if None in row:
                raise ValueError("Malformed CSV near line {}.".format(reader.line_num))
            values = [(row.get(columns[key]) or "").strip() for key in required]
            first, last, submission = values
            if not submission or submission.lower() in ("n/a", "na", "none", "null", "-"):
                missing_submissions += 1
                continue
            try:
                sid = numeric_id(submission)
                first, last = filename_part(first), filename_part(last)
            except ValueError as error:
                raise ValueError("CSV line {}: {}".format(reader.line_num, error))
            students.append((sid, first, last))
    return students, missing_submissions


def index_pdfs(folder):
    indexed = {}
    for path in sorted(folder.iterdir()):
        if not path.is_file() or path.suffix.lower() != ".pdf":
            continue
        match = re.fullmatch(r"(?:submission[_ -]?)?([0-9]+)", path.stem, re.I)
        if match:
            sid = numeric_id(match.group(1))
            indexed.setdefault(sid, []).append(path)
    return indexed


def copy_exclusively(source, destination):
    """Never overwrite, even if another process creates a file after checking."""
    created = False
    try:
        with source.open("rb") as incoming:
            with destination.open("xb") as outgoing:
                created = True
                shutil.copyfileobj(incoming, outgoing)
    except BaseException:
        if created:
            destination.unlink()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--csv", required=True, type=Path,
                        help="Grade CSV from this same assignment")
    parser.add_argument("--label", required=True,
                        help="Assignment label, for example Quiz1 or ExitTicket6")
    parser.add_argument("--folder", type=Path, default=Path("."),
                        help="Folder containing individual PDF files (default: current folder)")
    parser.add_argument("--output", type=Path,
                        help="Output folder (default: a renamed subfolder of --folder)")
    parser.add_argument("--include-id", action="store_true",
                        help="Append Submission ID; useful if students share the same name")
    parser.add_argument("--dry-run", action="store_true",
                        help="Show the planned filenames without copying anything")
    args = parser.parse_args()

    folder = args.folder.expanduser().resolve()
    csv_path = args.csv.expanduser().resolve()
    output = (args.output.expanduser() if args.output else folder / "renamed").resolve()
    if not folder.is_dir():
        raise ValueError("PDF folder does not exist: {}".format(folder))
    if not csv_path.is_file():
        raise ValueError("CSV file does not exist: {}".format(csv_path))
    if output == folder:
        raise ValueError("Choose a separate output folder for the renamed copies.")
    if output.exists() and not output.is_dir():
        raise ValueError("Output path is not a folder: {}".format(output))
    label = filename_part(args.label)
    students, absent = read_students(csv_path)
    pdfs = index_pdfs(folder)
    if not pdfs:
        raise ValueError(
            "No submission-ID PDFs were found. Unzip Export Submissions and "
            "point --folder at the folder containing files such as 12345678.pdf."
        )

    existing = {}
    if output.exists():
        for path in output.iterdir():
            key = normalized_key(path.name)
            if key in existing:
                raise ValueError("Ambiguous existing output names: {} / {}".format(
                    existing[key].name, path.name))
            existing[key] = path

    plan = []
    destinations = {}
    seen_ids = set()
    missing = []
    for sid, first, last in students:
        if sid in seen_ids:
            raise ValueError(
                "More than one CSV row has Submission ID {}. This script expects "
                "individual submissions; check the CSV before continuing.".format(sid)
            )
        seen_ids.add(sid)
        matches = pdfs.get(sid, [])
        if not matches:
            missing.append("{} {} (Submission ID {})".format(first, last, sid))
            continue
        if len(matches) != 1:
            raise ValueError("More than one PDF matches Submission ID {}: {}".format(
                sid, ", ".join(path.name for path in matches)))
        source = matches[0]
        suffix = "_" + sid if args.include_id else ""
        name = "{}_{}_{}{}.pdf".format(last, first, label, suffix)
        if len(name.encode("utf-8")) > 255:
            raise ValueError("Output filename is too long: {}".format(name))
        key = normalized_key(name)
        if key in destinations:
            raise ValueError(
                "Two CSV records would create {}. Check the names; if they are "
                "different students with the same name, rerun with --include-id.".format(name)
            )
        destinations[key] = source
        previous = existing.get(key)
        already_done = False
        if previous is not None:
            if previous.is_symlink() or not previous.is_file() or not filecmp.cmp(
                    str(source), str(previous), shallow=False):
                raise ValueError("A different file already exists: {}. Use a different "
                                 "--output folder.".format(previous))
            already_done = True
        plan.append((source, output / name, already_done))

    if not plan:
        raise ValueError("No PDFs matched the CSV. Use files and a grade CSV from "
                         "the same assignment; put the individual PDFs directly in --folder.")
    for student in missing:
        print("MISSING PDF: " + student)
    print("Students without a submission ID: {}".format(absent))
    if args.dry_run:
        for source, target, done in plan:
            print("{}: {} -> {}".format("ALREADY EXISTS" if done else "WOULD COPY",
                                        source.name, target.name))
        print("Preview only: no files were written.")
        return 1 if missing else 0

    output.mkdir(parents=True, exist_ok=True)
    copied = 0
    for source, target, done in plan:
        if done:
            print("ALREADY EXISTS: " + target.name)
            continue
        copy_exclusively(source, target)
        copied += 1
        print("COPIED: {} -> {}".format(source.name, target.name))
    print("\nFinished: {} copied, {} already present, {} missing PDFs.".format(
        copied, sum(done for _, _, done in plan), len(missing)))
    print("Output folder: {}".format(output))
    return 1 if missing else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, UnicodeError, csv.Error) as error:
        print("ERROR: {}".format(error), file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        print("\nStopped. Completed copies remain in the output folder.", file=sys.stderr)
        sys.exit(130)
