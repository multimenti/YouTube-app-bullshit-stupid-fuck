# ICC Levels

A TradingView indicator that draws your levels on the chart, tells you how far
price is from each one, and pings you when price crosses one.

Built from the NQ chart markup — the blue lines and price tags in that screenshot
are what this reproduces, except you type the numbers once instead of dragging
lines every session.

## Install

1. TradingView → **Pine Editor** (bottom panel) → **Open → New indicator**
2. Select everything in the editor and paste [`pine/icc_levels.pine`](pine/icc_levels.pine) over it
3. **Save**, give it a name, then **Add to chart**
4. Click the indicator's **settings gear** to type in your own levels

## Level syntax

One level per line, in the settings box:

```
price | label | type
```

Label and type are both optional, so all of these work:

```
29426
29426 | midpoint
29426 | midpoint | P
29,506.00 | overnight high | R
```

**Types** — these only set the colour:

| Code | Meaning      | Default colour |
|------|--------------|----------------|
| `R`  | resistance   | red            |
| `S`  | support      | green          |
| `P`  | pivot        | blue           |
| `T`  | target       | purple         |
| `X`  | invalidation | orange         |

Leave the type off and the level colours itself by which side of current price
it sits on — above is resistance, below is support.

**Zones** — two prices either side of a tilde draw a shaded box instead of a line,
which is what you want for FVGs, order blocks, and anything else with width:

```
29500~29520 | FVG | R
```

Blank lines and lines starting with `//` are ignored, so you can keep old levels
in the box commented out instead of deleting them.

## What it gives you

- **Lines and zones** extending right from the last bar (or both ways — there's a
  toggle), with a price + label tag at the right edge.
- **Distance table** in the corner, nearest levels first, with the gap to each one
  in points and an arrow for direction. Turn it off if it's in the way.
- **Alerts** on any cross, up or down. To arm them: right-click chart → Add alert →
  set **Condition** to `ICC Levels`, and pick **Any alert() function call**. The
  message names the level and which way price went through it.

## Settings worth knowing

| Setting | Why you'd touch it |
|---------|--------------------|
| Only draw levels near price | Hides everything outside a % band. Useful when you keep 30 levels in the box but only care about the ones in play. |
| Draw back this many bars | How far left the lines start. Lower it if the chart gets busy. |
| Extend lines left as well | Off by default — lines start at the current bar and run right. |
| Only on bar close | On by default, so alerts don't fire on a wick that gets bought back. Turn off for intrabar alerts. |

## Notes

- Levels are read once when the script loads. Change them in settings and the
  chart redraws — no need to re-add the indicator.
- Line, label, and box counts are capped at 500 each by TradingView. That's the
  ceiling on how many levels you can list.
- Nothing here is a signal or a strategy — it draws the levels you give it and
  tells you when price reaches them. What you do at those levels is on you.
