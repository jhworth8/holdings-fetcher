# Hand-copied days

These five days (Nov 2, 3, 10, 16 and 19, 2026) come from before the automatic fetcher
was running. They were copied by hand from the fund's daily holdings file into a
personal Excel workbook, one sheet per day, named by date ("11-2", "11-3", ...).

To make them readable like any other day, each sheet was rewritten in the fund's own
CSV format:

- The date is the sheet's name, which is the file's own "as of" date (confirmed by the
  person who copied them). The "as of" line itself wasn't copied.
- Columns were put back in the fund's order. Numbers are exactly as copied.
- Security identifiers come from the fund's own files, matched by symbol. They also
  agree with the identifier column on the sheets that had one. Two sheets (11-3 and
  11-19) had no identifier column.

Each day is complete: every holding is there, and the weights add up to 100%.

In `history.csv` these days are marked `Source = Hand copy`. If a real fund file for
the same date ever turns up, it replaces the hand copy automatically.
