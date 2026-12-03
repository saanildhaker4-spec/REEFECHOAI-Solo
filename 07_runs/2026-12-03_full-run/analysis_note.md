# Analysis note, run 2026-12-03_full-run

- 18 recordings, 430 clips; typical clip health -0.14 (the median clip).
- Soundscape types (registry model): Snapping chorus 35.3%, Rumble-masked 26.7%, Fish-active 19.3%, Sparse snapping 18.6%.
- Candidate pool for the blueprint: 206 clean clips above the typical clip, from 16 recordings.

## Confound check: time of day
- Early-morning recordings (n=10) vs late-morning (n=8): median health -0.03 vs -0.56 (difference +0.53, permutation p = 0.015); snaps per second 75 vs 67 (p = 0.001).
- Soundscape types by session (% of clips):

| session             |   Fish-active |   Rumble-masked |   Snapping chorus |   Sparse snapping |
|:--------------------|--------------:|----------------:|------------------:|------------------:|
| early (09:20-10:35) |          20.2 |            21.3 |              58.5 |               0   |
| late (11:00-11:45)  |          18.1 |            34.5 |               2.3 |              45.2 |

- Health by recording day:

| day        |   recordings |   health |
|:-----------|-------------:|---------:|
| 2025-11-06 |            8 |    -0.8  |
| 2025-11-07 |            2 |     0.07 |
| 2025-11-18 |            7 |    -0.12 |
| 2025-11-19 |            1 |     0.44 |

- Reading: any comparison between reefs must match recording time; time of day alone moves these scores.

## Not possible this run
- Treated vs control trends: no device registry says which reef each recording comes from.
- Fish-call counts carry about 15% false candidates (gate 1 spot check); trends in fish calls need larger changes to count.
