# Design system

One stylesheet, `apps/web/src/app/globals.css`, holds the whole system. Components in `apps/web/src/components` use its classes. There is no UI library and no second styling system. The website, the signed-in workspace and the Telegram Mini App all share it.

## Principles

1. **Progress is the main thing on the page.** People come to see where things stand and what to do next. Progress has one shape, the hexagon from the SCREED mark.
2. **Only real numbers.** A progress value, count or score is shown only when the API returns it or it follows directly from what the API returns. With nothing to show, the page says so.
3. **Rows, not a card for everything.** Related items share one panel with dividers.
4. **The brand gradient means progress.** It appears on the mark, on progress fills and on the landing hero, not as decoration.
5. **Plain words.** Buttons name the action. Status is never shown by colour alone.

## Tokens

| Group | Tokens | Notes |
| --- | --- | --- |
| Brand | `--navy` #050816, `--cyan` #18E0FF, `--blue` #3A6BFF, `--violet` #8B3DFF | Same in both themes |
| Surfaces | `--bg`, `--surface`, `--surface-2`, `--line`, `--line-strong`, `--track` | `--line-strong` is for control borders (3:1) |
| Text | `--text`, `--muted`, `--link` | 4.5:1 on every surface |
| Action | `--primary`, `--primary-hover`, `--on-primary` | A darker blue than the brand blue, so white text passes AA |
| Signal | `--signal` | Cyan on dark, deep cyan on light; current item, focus, done |
| Status | `--ok`, `--warn`, `--danger`, each with `-soft` | |
| Stages | `--stage-applied` … `--stage-closed` | The same colours in every pipeline view |
| Type | `--fs-xs` … `--fs-2xl` | Geologica variable, self-hosted, OFL licence in `src/app/fonts` |
| Space | `--s1` 4px … `--s8` 72px | |
| Shape | `--r-control` 8px, `--r-panel` 12px, `--hex` | |
| Motion | `--fast` 120ms, `--normal` 220ms, `--ease` | |

`tests/unit/design.test.ts` checks the contrast of both palettes and that the two copies of the dark palette stay equal.

## Themes

The device setting decides unless the visitor chooses Light or Dark. The choice is kept in the `screed_theme` cookie, so the server renders the right theme straight away. Inside Telegram, Telegram's own colours replace the neutral and action tokens, each only if it passes a contrast check (`lib/telegram.ts`).

The landing hero and the dashboard's "Next step" panel use `.stage-navy`: brand navy in both themes.

## Navigation

`lib/account-nav.ts` is the only place that says where pages live: seven areas, each with at most one row of sections. The sidebar, section tabs, bottom tab bar and the "More" page are all drawn from it. Add a page there first.

| Width | Navigation |
| --- | --- |
| 900px and up | Sidebar with areas, section tabs on top |
| Below 900px, and always in the Mini App | Bottom tab bar (Home, Discover, Applications, Prepare, More), section tabs on top |

Signed-out visitors get the public header on `/jobs` and `/companies`; signed-in ones stay in the workspace.

## Components

| Need | Use |
| --- | --- |
| Page title, summary, actions, way back | `PageHead` |
| A group of related things | `Panel`, or `.panel`; lists inside use `.rows` and `.item` |
| Score or share of a whole | `HexProgress` (always with a text label) |
| Linear progress | `Meter` |
| Yes, no, unknown | `Tick` |
| Steps in a fixed order | `SetupSteps`, `StageTrack`, `PlanProgress` (`.steps`) |
| Applications by stage | `Funnel` |
| A job | `JobCard` |
| Nothing here, failed, loading | `EmptyState`, `ErrorState`, `LoadingList` |
| Icon | `Icon` |

## States

- **Empty:** say what will appear and give one action that fills it.
- **Loading:** a skeleton in the shape of the content. Put `<Suspense>` inside the page, after the sign-in check. A `loading.tsx` above the account pages would turn redirects and "not found" into HTTP 200.
- **Error:** what failed, in the API's words, and how to try again. The user's input stays in place.
- **Saving:** the button says so, and the result goes to a live region.

## Motion

Movement shows a change: a page settles in, progress fills, a dropped card lands, a saved job confirms. Text never fades in, so it is readable from the first frame. `prefers-reduced-motion` turns all of it off.

## Accessibility

WCAG 2.2 AA is the floor. `tests/e2e/experience.spec.ts` opens every workspace page at 1360px and 320px, in light and dark, and fails on any axe violation or sideways scrolling. Drag and drop always has an equivalent: every application card has a status menu. Controls are 41px high, 44px on touch screens; no target is under 24px.

## Mini App

The same pages with Telegram's colours, no website chrome, tabs that stay under Telegram's header, safe-area padding at top and bottom, the Back button and light haptics. It is a mode, not a second frontend (`:root[data-miniapp]`, section 10 of the stylesheet).
