# Job function and seniority

How SCREED decides what kind of work a job is and at what level, how sure it is, and how matching uses it. Decision D-176. **Built and tested locally on 2026-12-29; not merged, not deployed.**

## In short
- **Rules, no AI, no outside service.** The same title always gives the same answer.
- **Function and seniority are separate.** Neither is worked out from the other.
- **The advert's title is stored as the source wrote it.** Rules read a normalised copy that is never stored.
- **"Unknown" is an answer**, with a reason.

## Where labels come from
| Step | Code | What happens |
|---|---|---|
| Import | `ingestion/connectors/*` | Himalayas, Remote First Jobs and a few others send a seniority label. No live source sends a job function |
| Classification | `intelligence/enrichment.py`, `intelligence/titles.py` | Title and label are weighed. Results go to `jobs.seniority` and `jobs.job_function`, the reasoning to `jobs.field_provenance` |
| Rerun | `catalogue/reclassify.py` | After a rule change, with the source's label kept |
| Matching | `matching/service.py`, `matching/engine.py` | Reads the labels and compares titles |
| Search, saved searches, alert rules | `api/search.py`, `notifications/generation.py` | Filter on the first function and level only |

## Vocabulary
Unchanged: 12 functions and 7 levels.

| Level | Covers |
|---|---|
| `intern` | Internship, Praktikum, working student, SIWES |
| `junior` | Junior, entry level, graduate, trainee, apprentice, NYSC |
| `mid` | Mid-level, intermediate, semi-senior, pleno |
| `senior` | Senior |
| `lead` | Lead, team lead, Teamleiter, engineering manager |
| `principal` | Principal, and staff in technical roles ("Staff Engineer", not "Staff Nurse") |
| `executive` | Director, head of, vice president, chief … officer |

A bare **"Manager"** gives no level: a Product Manager, a Hostel Manager and a Territory Manager have no level in common. Principal and staff share a level, as do director and chief officer. Splitting them would change the order that matching measures distance in, and saved preferences.

**Why no more functions now.** About half of all open jobs are outside the 12 functions: teaching, health, driving, hospitality, administration. They stay without a function. A full taxonomy exists on an unmerged branch (`d08d10a`), and a second, different one here would only have to be undone.

## How a title is read
**Function** (`read_function`)
1. The role is what stands before a spaced dash, comma or bar, without brackets. Later parts count only if the role names no function, with 0.1 less confidence.
2. Roles outside the vocabulary (teacher, nurse, driver, secretary, …) end the search: a "Software Engineering Trainer" teaches.
3. Whole role names come before single words: "sales engineer" before "engineer", "recruiter" before "data".
4. "Sales & Marketing", "Marketer / Content Creator" and data engineers have two functions. The second goes to `also`.

**Seniority** (`read_seniority`)
1. Next to each other the higher level counts: "Senior Director" is executive.
2. Between a slash, "or" or a dash it is a range: "Senior/Principal" is senior, with principal in `also`.
3. Someone else's level does not count: "Assistant to the Managing Director".
4. Nothing is concluded from years of experience.

**A job board's label**
| Title | Label | Result | Confidence |
|---|---|---|---|
| States a level | Same | That level, origin `source` | 1.0 |
| States a level | Different | The title's level; the label in `source_value` | Of the rule |
| States none | Any | The label, origin `source` | 0.7 |
| "Client Success Executive" | Executive | Unknown: the label repeats the job's name | – |

*Why keep a label nobody confirms?* Among open jobs whose title states no level and whose text names years of experience, "mid" went with 2–4 years in 551 of 667 cases on Himalayas, and "senior" with 5 or more in 193 of 242. Too few cases exist for the other labels.

Confidence orders the evidence. It is not a probability.

## What is stored
| Key in `field_provenance.job_function` / `.seniority` | Meaning |
|---|---|
| `origin` | `source`, `inferred` (from the title), `unknown`, or `source_unrecognized` with `raw` |
| `confidence`, `rule`, `by` | How sure, which rule, which version |
| `also` | A second function, or the other end of a range |
| `source_value` | The label the title overruled |
| `reason` | Why it is unknown: `not_stated`, `outside_vocabulary`, `source_label_not_supported` |

## Matching
| The job's title is | Title counts | Highest score without a shared skill |
|---|---|---|
| The role the person named | up to 1 | 74 if only the title matches; otherwise no cap |
| Related: same field, another title | 0.5 | 64 |
| Partly the same words | 0.4–0.8 | 64 |
| Different, in a chosen function | 0 | no match (D-168; 59 in the release of 2026-12-30) |
| Different, in no chosen function | 0 | 49 (weak) |

- **General words alone are no likeness:** engineer, manager, officer, analyst and the like, unless the person asked for just that ("Engineer").
- **Fields** are software, civil, electrical and mechanical engineering, and office assistance. They are worked out when matching and not stored. Someone whose titles are all software gets no credit for civil, electrical or mechanical engineering, and the other way round. A "Systems Engineer" could be either and counts as engineering.
- **A second function** counts half. **Work outside the vocabulary** counts as not matching; **unknown** work as missing information.

## Kinds of mistake and what is expected
Real titles unless marked. Each has a test in `test_titles_unit.py` or `test_matching_unit.py`.

| Mistake | Example | Before | Now |
|---|---|---|---|
| Label beats title | Lead Recruiter, label "mid" | mid | lead |
| | Business Operations Intern, label "entry-level" | junior | intern |
| Staff and principal | Staff Data Scientist, label "senior" | senior | principal |
| | Registered Community Staff Nurse | principal | unknown |
| Manager and lead | Engineering Manager | unknown | lead |
| Trainees missed | Management Trainee | unknown | junior |
| Someone else's level | Personal Assistant to the Managing Director | executive | unknown |
| A word, not a level | Lead Generation … Specialist | lead | unknown |
| Range flattened | Senior/ Principal Product Manager | principal | senior, also principal |
| Setting taken for the role | Technical Recruiter, Data Center Infrastructure | data | people |
| | Assistant Lecturer – Data Science | data | outside vocabulary |
| Chance letters | … Up to $18/hr | people | unknown |
| Other languages | Softwareentwickler Java | unknown | engineering |
| Same work, other name | Python Developer for a Software Engineer | 49, weak | 64, related |
| General word | Mechanical Engineer for a Software Engineer | 76, **strong** | 49, weak |
| Exact below unrelated | Software Engineer for a Software Engineer | 74 | 74, now first |
| Certainty | Any label | 1.0 | 0.7 if the title is silent |

Scores are for a person who gave only the title, a country and remote full-time work. **Seniority from years of experience** was on the list of suspects and was not found: neither version does it. A test keeps it so.

## Measurements
Titles are from the live catalogue, half of them Nigerian. **They were labelled by the author of the rules**, some corrected after an independent challenge; no outsider has checked them. Disputed ones are not scored.

| Sample | | Precision | Recall | Accuracy | No answer |
|---|---|---|---|---|---|
| **250 fresh titles**, drawn and labelled after the rules were fixed | Function before | 0.877 | 0.669 | 0.750 | 50 % |
| | **Function after** | **0.966** | **0.827** | **0.882** | 44 % |
| | Seniority before | 0.818 | 0.818 | 0.940 | 78 % |
| | **Seniority after** | **0.977** | **0.955** | **0.990** | 79 % |
| 398 titles seen while writing the rules | Function before | 0.935 | 0.735 | 0.812 | 50 % |
| | Function after | 1.000 | 0.986 | 0.991 | 37 % |
| | Seniority before | 0.891 | 0.804 | 0.934 | 74 % |
| | Seniority after | 1.000 | 0.990 | 0.997 | 71 % |

- **Only the fresh sample says how the rules do on new titles.** A few of its misses were fixed afterwards (function precision 0.976, recall 0.871 on the same titles), so it is no longer fresh. Draw another one next time.
- "No answer" is mostly right: the title names no level, or work outside the vocabulary.
- Labels of titles that state no level are not scored, 40 in the fresh sample: the title cannot tell whether they are right.

**Matching**, six profiles (software engineer, data analyst, accountant, recruiter, HR officer, sales executive) over the 547 of those titles with an undisputed function, skills left out:

| | Before | After |
|---|---|---|
| Jobs scoring 50 or more in another function | 48 | 1 |
| Jobs in the right function scoring below 50 | 113 | 49 |

This uses mostly titles the rules were written with, so it is the better case.

**Speed**, on a development machine with 20,000 invented rows, 5,000 candidates for one profile:

| | Before | After |
|---|---|---|
| Candidate query | 78–83 ms | 120–173 ms |
| Scoring | 344–396 ms | 366–456 ms (546 ms right after an upgrade) |
| Classifying a title | 65 µs | 115 µs |
| Classifying 500 jobs again, with writing | 1.1 s | 1.2–1.5 s |
| Jobs matched again after an upgrade | all | 47 % |

Not measured in production.

## Known limits
- **Not read:** Chinese, Korean and most Swedish, Spanish and French titles outside software; misspellings ("Socal Media Manager").
- **Nigerian public-service grades** ("Chief Library Officer") are not company levels. "Chief … Officer" is read as executive.
- **`also` is not searched.** A Sales & Marketing Officer is found under Marketing only.
- **Labels the version before dropped cannot be recovered** for jobs it has already classified again, until the source sends a changed advert.
- **Mechanical and civil engineering** stay in the same function: without a target title, a civil engineer who chose the function sees mechanical jobs too; with one, not (D-168).

## References
Read on 2026-12-29.

| Source | State | Used for |
|---|---|---|
| ISCO-08, ILO ([structure](https://www.sachsen.de/en/download/ISCO08.pdf)) | In force. Under revision, planned for the 2030 censuses ([ILO progress report, November 2025](https://unstats.un.org/unsd/classifications/Meetings/UNCEISC2025/Day2_Session_9b_ISCO-08_revision_progress_2025.pdf)) | Software (25) apart from engineering (214, 215). Teaching (23) and health (22) as groups of their own. Systems administrators (2522) with IT |
| O*NET 31.1, US Department of Labor ([database](https://www.onetcenter.org/database.html), [Software Developers](https://www.onetonline.org/link/details/15-1252.00)) | Current release | Which titles count as one occupation: Application Developer, DevOps Engineer and Software Engineer are all 15-1252 |

Neither describes career levels. ISCO skill levels and O*NET job zones rate what an *occupation* asks for, not whether a post is junior or senior, so the seven levels are SCREED's own.
