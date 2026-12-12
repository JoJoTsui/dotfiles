# Nature-style workflow figures

Nature Portfolio's figure guide applies to *Nature* and *Nature Methods*. The
official requirements are the authority; this page turns them into a workflow
recipe for the bundled renderer.

## Official requirements

- Main figures are vector files with editable layers. PDF, EPS, and AI are
  preferred; plain SVG is accepted.
- Use RGB, standard sans-serif fonts (Arial or Helvetica), and editable text.
  Do not outline text. Embed TrueType 2 or 42 fonts in the final PDF/EPS.
- Text must be 5–7 pt at final printed size. Panel labels are 8 pt, bold,
  upright, lowercase.
- Printed widths are 89 mm (single column) and 183 mm (double column). Maximum
  height is 170 mm.
- Avoid background grids, drop shadows, patterns, decorative icons, coloured
  text, and text over busy backgrounds. Use an accessible colour palette and
  keep essential distinctions available through labels or keylines.
- Keep the figure simple. Move explanatory prose and non-essential detail to
  the legend.

Sources:

- [Preparing figures — specifications](https://research-figure-guide.nature.com/figures/preparing-figures-our-specifications/)
- [Building and exporting figure panels](https://research-figure-guide.nature.com/figures/building-and-exporting-figure-panels/)
- [Nature formatting guide](https://www.nature.com/nature/for-authors/formatting-guide)

## Renderer recipe

Archify's presentation defaults target screens, not print. A wide showcase with
7 px fine text becomes about 3.3 pt at 183 mm and is not suitable for a main
figure. Use this recipe instead:

1. Use schema v2 and `meta.quality_profile: "showcase"`.
2. Use `meta.visual_preset: "editorial"`, `meta.feedback_links: false`, and
   `meta.legend.mode: "hidden"`.
3. Use a compact three-lane, four-column composition for a six-step method.
   Set node widths to 180 px. The bundled example measures 888 × 440 units.
4. Keep node and lane labels only. Omit sublabels, tags, cards, phases, groups,
   and non-essential edge labels. Their 7–8 px type does not survive journal
   reduction.
5. Use short, specific labels. Explain inputs, outputs, and conditions in the
   figure legend rather than adding fine print to the drawing.
6. Export at 183 mm. The bundled example projects to 183 × 90.7 mm with
   5.84–6.43 pt text and passes the wrapper's checks.
7. Use 89 mm for a simpler vertical flow. Fitting the height cap can reduce
   the final width. Check the size and text projection in the receipt.

## Export verification

The export receipt gives the actual physical width, height, and projected
font range. The staged smoke check compares the receipt to the millimeter
attributes in the emitted SVG. [SVG viewport sizing](https://www.w3.org/TR/SVG/coords.html#IntrinsicSizing)

The SVG keeps `<text>` elements editable. It does not embed Arial/Helvetica
font bytes. For submission, verify that the SVG is self-contained and save PDF
or EPS with fonts embedded and text retained in Illustrator or Inkscape.

## presentations

For slides and talks, use the `presentation` command. It keeps Archify's
embedded presentation font and produces interactive HTML plus light/dark SVG.
The journal checks apply only to `export`, not to presentation assets.
