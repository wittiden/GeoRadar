---
name: frontend-without-cliches
description: Design and review product interfaces that avoid recurring AI-generated UI clichés while preserving usability, accessibility, and the product's visual identity.
---

# Frontend without clichés

Start with the user's main action, real data, existing language, and available API. Pick a visual direction from the domain. Define the hierarchy, type roles, palette, spacing, and surface treatments before building components.

Review each screen against this catalog. A pattern is a prompt to inspect its purpose. Retain conventions that support the workflow or an established brand.

| Area | Recurring defaults to challenge | What to check instead |
| --- | --- | --- |
| Composition | Centered hero with two CTAs, three equal feature cards, obligatory bento grid, oversized headings, nested cards, empty decorative columns | Use the actual workflow to decide what leads. Use tables for comparable records, maps for geographic data, and headings for navigation. |
| Color and surfaces | Purple-to-blue gradients, gradient text, neon glows, blurred orbs, frosted glass, dark slate by default, fake grids and noise, overused shadows | Assign colors to selection and meaning. Use surfaces and dividers only where grouping requires them. |
| Type and spacing | Default font stack without checking glyphs, tiny tracked eyebrows, mono everywhere, mixed grays, identical rounding, pills on every label | Check the product's languages and numeric columns. Set a clear type scale, consistent gaps, and purposeful shapes. |
| Icons and imagery | Sparkles, rockets, robot motifs, emoji as controls, icon boxes on every row, stock illustrations unrelated to the product | Prefer direct labels and assets that convey domain information. Label icon-only controls. |
| Copy and evidence | “Supercharge” language, redundant subheads, generic adjectives, fabricated KPIs, testimonials, logos, activity, and sample data presented as live | Use specific verbs and real values. Label sample data explicitly. |
| Interaction | Pulsing buttons, gratuitous entrance animation, hover-only disclosure, dead controls, decorative charts, missing keyboard focus | Connect actions to real behavior. Use movement for feedback when helpful and respect reduced motion. |
| States and layout | Happy-path-only screens, false zeroes during errors, desktop layout squeezed onto a phone, color-only statuses | Build loading, empty, error, and recovery states. Verify keyboard access, contrast, responsive reflow, and long real labels. |

Before shipping, exercise the primary flow with representative data, no results, and a failed request. Review phone and desktop layouts and confirm that each heading, label, and control earns its space.

## Sources

- [Anthropic on convergence in generated frontend design](https://claude.com/resources/articles/improving-frontend-design-through-skills)
- [Signs of AI Design field guide](https://github.com/febbhav/signs-of-ai-design)
- [Unslop UI pattern catalog](https://unslop.tools/ui)
- [Goop on generated UI patterns and missing states](https://goop.so/blog/ai-slop-ui)
- [W3C WCAG 2.2](https://www.w3.org/TR/wcag/)
