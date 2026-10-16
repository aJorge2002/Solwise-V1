"""A synthetic copy of an owner's real stock report: the same mess (title rows, a section row, a printed total that is an error, quantities
as text, an identical repeated line, a SKU on two lines, negative stock, blanks, eight date styles), with invented names only."""

TITLE_ROWS = [
    "ACME WAREHOUSE STOCK REPORT,,,,,,,,",
    "Run by: synth-user   Run date: 01/10/2026 08:14,,,,,,,,",
    "** figures from the till system, adjusted by hand **,,,,,,,check vs earlier count!,",
    ",,,,,,,,",
]
HEADER = "SKU,Description,Bin Loc,Qty On Hand,Qty Allocated,Unit Cost,Reorder Pt,Last Count,Notes"
LINES = [  # file row = index + 6 (4 title rows, 1 header row)
    "SW-A1-2PK,Alpha twin kit,A12-3,327,14,38.5,25,2026-06-29,",                       # 6   stale
    "SW-B6-1,Bravo adapter,C12-5,377,13,14.2,20,08/15/2026,",                          # 7
    "SW-C3-AP,Charlie access point,A04-2,16 units,1,61,40,17/08/2026,",                # 8   '16 units', below reorder
    "SW-D1-OUT,Delta outdoor AP,C11-6,287,25,72.4,40,2026-07-24,",                     # 9
    "SW-D1-OUT,Delta outdoor AP,C11-6,287,25,72.4,40,2026-07-24,",                     # 10  identical repeat of row 9
    "SW-E8-POE,Echo 8-port switch,B13-1,229,75,44.1,25,08/29/2026,",                   # 11
    "SW-F24-MG,Foxtrot 24-port switch,A04-3,-14,35,118,20,06/12/2026,NEG STOCK?? SECRET-NOTE-1",  # 12  negative, two-way date
    ",,,,,,,,",                                                                         # 13
    "--- Bay C ---,,,,,,,,",                                                            # 14  section row
    "SW-G4-LTE,Golf router,B10-3,49,45,96.3,20,09/02/2026,",                           # 15  two-way date
    "SW-H5-X,Hotel router,B02-5,274,15,TBC,50,15 September 2026,",                     # 16  cost unknown
    "sw-a1-2pk ,Alpha twin kit,A12-3,12,14,38.5,25,2026-06-29,dup? SECRET-NOTE-2",     # 17  same SKU, other numbers
    "SW-I6-50,India cable box,B10-2,316,113,21.8,100,09/06/2026,",                     # 18  two-way date
    "SW-J6A-D,Juliet cable drum,B02-2,338,29,142,20,19-Jul-26,2 drums damaged",        # 19  89 days: not stale
    "SW-K8-OM,Kilo antenna,B03-3,232,81,9.7,50,27 June 2026,",                         # 20  stale
    'SW-L5-KT,Lima link kit,C11-1,,89,158,40,2026-08-21,"could not count, bay blocked"',  # 21  quantity unknown
    "SW-M30-IN,Mike injector,A03-4,273,93,7.9,,05 July 2026,",                         # 22  reorder unknown, stale
    "SW-N3-3PK,November mesh pack,A11-3,352,71,88,20,30/06/2026,",                     # 23  stale
    "SW-O-USB,Oscar dongle,B05-1,412,40,11.4,25,25.09.2026,",                          # 24
    "SW-P9-RK,Papa rack,A11-4,367,40,64,,22 September 2026,",                          # 25
    "SW-C3-AP-B,Charlie access point (B-stock),RET-01,23,0,45,,n/a,refurb - not listed yet",  # 26  no count date
    "SW-Q-OLD,Quebec old router (DISCONTINUED),Z99-1,311,0,8.2,,2024,obsolete",        # 27  year only: stale
    ",,,,,,,,",                                                                         # 28
    ",TOTAL,,#VALUE!,,,,,",                                                             # 29  the sheet's own total (an error)
]
STOCK_CSV = ("\n".join([*TITLE_ROWS, HEADER, *LINES]) + "\n").encode("utf-8")
STOCK_LINE_COUNT = 20                       # stock lines (the section row, blank rows and the total row are not lines)
VALUE_COUNTING_THE_REPEAT_ONCE = "177015.20"
VALUE_COUNTING_THE_REPEAT_TWICE = "197794.00"
OLD_LINES_SHEET = [["old stock lines - ignore?", "", "", ""], ["SW-OLD1", "Old powerline", "4", "5.10"], ["SW-OLD1", "Old powerline", "4", "5.1"]]
