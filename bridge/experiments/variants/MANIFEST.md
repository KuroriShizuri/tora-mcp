# Variant manifest — TORA LP header black-box experiment

Base file: test.txt (Reddy Mikks). Known solution: x1=3, x2=1.5, z=21.

| File | Changed | Loads? | Error message | Solution same? |
|---|---|---|---|---|
| variant-L1-7.txt | l1=3000->7 |  |  |  |
| variant-L1-1.txt | l1=3000->1 |  |  |  |
| variant-L1-99999.txt | l1=3000->99999 |  |  |  |
| variant-L2-1.txt | l2=5->1 |  |  |  |
| variant-L2-9.txt | l2=5->9 |  |  |  |
| variant-L4-2.txt | l4=1->2 |  |  |  |
| variant-L4-0.txt | l4=1->0 |  |  |  |
| variant-L6-1.txt | l6=2->1 |  |  |  |
| variant-L6-3.txt | l6=2->3 |  |  |  |
| variant-L6-4.txt | l6=2->4 |  |  |  |
| variant-L3-1.txt | l3=2->1 |  |  |  |
| variant-L3-3.txt | l3=2->3 |  |  |  |
| variant-L7-1.txt | l7=4->1 |  |  |  |
| variant-L7-3.txt | l7=4->3 |  |  |  |
| variant-L7-5.txt | l7=4->5 |  |  |  |
| variant-ALL.txt | l1=3000->7, l2=5->1, l4=1->2, l6=2->3 |  |  |  |

Fill the last three columns per file after opening it in TORA on Windows. See ../EXPERIMENT.md for instructions.
