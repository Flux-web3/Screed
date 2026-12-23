# Product design audit and direction

What was wrong with the first redesign (`e39786c`), what we looked at outside
SCREED, and what changed because of it. The resulting rules are in
[DESIGN_SYSTEM.md](DESIGN_SYSTEM.md); this file is the reasoning.

## 1. Audit of the previous build

Method: every route rendered in Chromium at 1360, 768, 390 and 320 px, light and
dark, and as a Mini App in Telegram's light and dark themes, with a populated
test account; plus a read of the components, the API types and the tests.

| # | Problem | Effect on a job seeker |
|---|---------|------------------------|
| 1 | The landing page showed no product until several screens down. (The hero itself was strong and stays; see section 4.) | A visitor could not tell what SCREED looks like. |
| 2 | Every page was a title, a grey subtitle and a stack of equally weighted bordered cards. | Nothing said what to look at first. |
| 3 | Five hues at once, and a rainbow pipeline bar in which colour had no order. | Colour carried no information. |
| 4 | On Applications the board sat under a summary bar, two cards and a filter form, scrolled sideways on a laptop, and put a full-size select on each card. | The most used screen opened on its controls, not its content. |
| 5 | Matches and search opened on a filter form (a full screen on a phone). | Results were below the fold. |
| 6 | A job page offered five buttons of equal weight; Apply scrolled away. | The main action was hard to find again after reading. |
| 7 | An application opened on forms. What is due came after them. | "What do I do next?" was the last thing answered. |
| 8 | Below its "Next step" panel the dashboard was many equal cards; skills and readiness were not visible. | Counts, not direction. |
| 9 | Progress was drawn five ways (a percentage, a fraction in a hexagon, a thin bar, numbered nodes, ticks). | No shared sense of "how far am I". |
| 10 | Times were raw UTC strings ("8 Jan 2027, 13:30 UTC"). | People had to do arithmetic to know when an interview is. |
| 11 | The document editor was a form; the document itself could only be seen by downloading it. | Editing blind. |
| 12 | In Telegram, the native main button was unused, the tab bar stayed on focused screens, and "More" was a long wall. | It read as a website in a frame. |
| 13 | No quick way to jump to a page, an application or a search. | Every move went through the sidebar. |

## 2. What we looked at

Read or viewed directly unless marked otherwise.

| Source | Finding we used | Decision |
|--------|-----------------|----------|
| Linear, [A calmer interface for a product in motion](https://linear.app/now/behind-the-latest-design-refresh) and [changelog, 12 March 2026](https://linear.app/changelog/2026-03-12-ui-refresh) | "Don't compete for attention you haven't earned"; structure "felt, not seen": dimmer sidebar, compact tabs, fewer separators. | A quiet frame around one content sheet; sections split by space and a hairline, not boxes. |
| Linear, [How we redesigned the Linear UI](https://linear.app/now/how-we-redesigned-the-linear-ui) | Reduce noise, align, raise hierarchy and density. | One strong element per screen; everything else steps back. |
| Home pages of Linear, Attio, Notion, Ashby and Huntr | Each shows its real interface in the first screen, with one or two calls to action and neutral primary buttons. | The workspace itself, built from the same components and labelled as example data, comes directly after the hero. |
| Huntr, [The job board](https://help.huntr.co/en/articles/13413245-the-job-board) | The board is the first thing on the page; compact cards; dragging plus a menu. | Board first, filters in one line, status menu quiet until used. |
| Ashby, [Candidate pipeline](https://docs.ashbyhq.com/candidate-pipeline) and [activity statuses](https://docs.ashbyhq.com/understanding-candidate-activity-statuses) | A strip of stages with counts that doubles as the filter; status says whose turn it is. | The stage strip, on the dashboard and above the board. |
| Greenhouse, [Visual Candidate Pipeline](https://support.greenhouse.io/hc/en-us/articles/4874727408795-Visual-Candidate-Pipeline) | Days in stage, highlighted when action is due. | Cards show days in stage, and warn only when a follow-up is overdue. |
| Nielsen Norman Group on [progressive disclosure](https://www.nngroup.com/articles/progressive-disclosure/) and [empty states](https://www.nngroup.com/articles/empty-state-interface-design/) | Show the few important options first; empty states give status, a cue and a way forward. | Filters, forms and secondary actions open on demand. |
| GOV.UK, [Complete multiple tasks](https://design-system.service.gov.uk/patterns/complete-multiple-tasks/) and [Question pages](https://design-system.service.gov.uk/patterns/question-pages/) | One thing per page; a task list with statuses; leave and return. | Onboarding is one question per page beside a resumable list. |
| W3C, [What's new in WCAG 2.2](https://www.w3.org/WAI/standards-guidelines/wcag/new-in-22/) | Focus not obscured, dragging alternatives, 24 px targets, redundant entry. | Scroll padding around sticky bars; every drag has a menu; targets 24 px or more, 44 px on touch. |
| Telegram, [Mini Apps](https://core.telegram.org/bots/webapps) | Dynamic theme colours, safe areas, `MainButton`, `SecondaryButton`, `BackButton`, `SettingsButton`, haptics. | Focused screens use the native buttons and hide the tab bar. |
| web.dev, [prefers-reduced-motion](https://web.dev/articles/prefers-reduced-motion) | Motion must be removable without losing meaning. | Motion only confirms a change; reduced motion turns it off. |

**Not inspected.** Teal's pages refuse automated visits, so only search-result
summaries were seen. Raycast was behind a security check. Apple's Human Interface
Guidelines, Material Design and LinkedIn's help pages returned no readable text.
Nothing here relies on them. The signed-in areas of the products above were seen
only through their public documentation and images. No user interviews or usability
tests were carried out; the judgements above are expert review.

## 3. Direction: a path, not a pile of cards

1. **One sheet.** Navigation lives on a quiet frame. Content sits on a single
   sheet. A box is used only for something you can pick up, open or fill in.
2. **Colour is earned.** Ink, white and cool greys do the work. Blue is the main
   action. The brand gradient appears where something has progressed, in a score, and
   on navy ground: the landing hero and closing band, the panel beside sign-in, and
   the next step. A warning colour means
   something is overdue or needs checking.
3. **One progress language.** The channel cut through the SCREED mark becomes a
   slanted, segmented track for things you do in steps: a setup step, a checklist
   task, a stage. The closed hexagon is for one whole: a score out of 100, or the six
   areas of the career map.
4. **What next, then what is.** Every workspace page answers "what do I do now?"
   before showing its records.
5. **The tool in front, controls behind.** Results and boards open the page;
   filters fold into one line.
6. **The same product in Telegram,** using Telegram's own buttons and colours.

## 4. Previous build or this one, page by page

The owner asked for the stronger version of each page, not the newer one. Both were
compared page by page.

| Page or part | Kept | Why |
|--------------|------|-----|
| Landing hero | **Previous** | The headline, search and journey hexagon say what SCREED is, in its own visual voice. The replacement was a cleaner but more ordinary product page. |
| Landing below the hero | This build | Shows the real interface, then the journey with working examples. |
| Main button colour | **Previous** (brand blue) | The replacement, dark ink, was neutral to the point of anonymous. |
| Match score | **Previous** (hexagon) in the new right-hand column | Easier to scan than a plain number, and recognisably SCREED. |
| Dashboard, "Next step" | **Previous** look (navy, brand edge, white button), new layout with the steps after it | The pastel replacement did not hold the page. |
| Rest of the dashboard | This build | Stages, agenda, setup and career map replace equal cards. |
| Onboarding | This build | One question at a time, with a list that shows every step's state. |
| Find jobs, matches | This build | Results open the page; filters fold into one line. |
| Job page | This build | Apply stays in reach; on a phone the match comes before the description. |
| Applications, application page | This build | Board first, days in stage, what is due before the forms. |
| Preparation, documents, profile, settings | This build | Checklist progress, live document preview, one sheet instead of stacked cards. |
| Mini App | This build | Telegram's own buttons, colours and grouped sections. |

## 5. Every measure and where it comes from

| Shown | Source | Rule |
|-------|--------|------|
| Setup track | Completeness sections, resumes, alert settings | One segment per required step. |
| Career map, "n of 6 in place" | Profile completeness, documents, applications, preparation plans | Each side has a stated yes/no test, written next to it. It is not a score. |
| Profile score | `completeness.score` from the API | Shown with the API's own explanation. |
| Match score | Matching engine | Never without its category and reasons. |
| Stage strip | `by_status` from the API | Counts only. |
| Days in stage | `status_changed_at` | Whole days since the last change. |
| Stage track on an application | Its recorded history | A skipped stage is not shown as reached. |
| Preparation track | Plan tasks and answered questions | One segment per task. |
| Skills in demand | Open jobs with the target titles | Says how many jobs it is based on, and warns when there are few. |
| Response rates | Analytics endpoint | Withheld by the API on small samples. |

## 6. Limits of the current API

Documented rather than worked around:

- **No total for jobs or matches.** Search returns pages, not a count, so the
  interface says how many are shown and never "1,234 jobs".
- **The skill list on a job is what the listing states.** Readiness for one job is
  shown per listed skill; there is no overall readiness figure to show.
- **No spoken practice or AI coaching.** Practice is written, and feedback comes
  from fixed rules. The interface says so.
- **Companies carry little detail** (name, site, open jobs), so there is no company
  profile, size or rating.
- **No server-side time zone.** Pages are rendered in UTC and switch to the
  reader's own time zone in the browser.
- **Documents are structured text,** exported by the API as PDF or Word. The
  preview shows the content and order, not the exact page breaks of the export.

## 7. How it was checked

- **Automated tests:** 108 unit tests, 107 browser tests against the mock API and 20
  integration tests against the real API and a new PostgreSQL database. The browser
  tests open every workspace page at desktop width and 320 px, in light and dark, and
  fail on any axe violation (WCAG 2.2 AA rules), sideways scrolling or a control cut
  off at the edge.
- **The decisions above,** measured in Chromium at 320, 390, 768, 1024, 1360 and 1920 px
  in light and dark, and at 320 and 390 px in a simulated Telegram: the hero, blue
  action, hexagon scores and navy next step; next step before records; results in the
  first screen; Apply in reach after scrolling; Telegram's own buttons.
- **Three browser engines,** on a local production build: Chromium 158, Firefox 162 and
  WebKitGTK 2.52 opened 24 pages at 320, 360, 390, 820, 1024 and 1360 px in light and
  dark. Each was checked for sideways scrolling, controls off screen, text wider than
  its control, and overlapping controls or text; then keyboard order, visible focus, the
  command menu, filters and the theme switch. Below 447 px, the narrowest its window
  goes, WebKit was measured in a frame of the exact width.
- **Telegram's own published script** with a simulated phone behind it, as versions 6.0,
  6.7, 6.9, 7.10, 8.0 and 9.1: main, back and settings buttons, theme change, safe areas,
  start links, and what happens when a version lacks a button.
- **Not checked:** a real Telegram client, a real iPhone or Android device, Safari itself
  (WebKitGTK shares its engine but not Apple's own parts), a person using a screen
  reader, or job seekers using the product.
- **Vercel previews cannot be used for checking yet.** Every page answers 500 on every
  branch, because the preview environment has no `SCREED_API_URL` or https
  `NEXT_PUBLIC_SITE_URL`, and the server refuses to start without them.

Results for an exact commit are on its pull request.
