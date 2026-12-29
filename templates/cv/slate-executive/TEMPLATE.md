# Template: slate-executive

- **Type:** CV
- **Source extension:** .tex
- **Engine/toolchain:** lualatex
- **Page limit:** 2 pages
- **Fonts:** Lato (system / TeX distribution font — `lato` package)
- **Class/packages:** `article`, `geometry`, `lato`, `xcolor`, `titlesec`, `enumitem`, `fontawesome5`, `amssymb`, `microtype`, `needspace`, `hyperref` (all standard MiKTeX / TeX Live packages)

## Compile command

    cd <output dir> && lualatex -interaction=nonstopmode <file>.tex

Note: On Windows PowerShell, delete any stale PDF before compiling (`Remove-Item -ErrorAction SilentlyContinue <file>.pdf`) or inspect the build log if compilation fails. Use `-output-directory=build` when desired to keep auxiliary files tidy.

## Style rules

- **Layout:** Clean single-column, ATS-friendly layout on A4 paper with balanced margins (`1.15cm` top/bottom, `1.35cm` left/right). No sidebars, photos, or skill bars.
- **Colors:** Dark slate-blue (`#2B4159`, `slateprimary`) for name, section headings, contact icons, and triangle bullets; dark charcoal (`#222222`, `bodytext`) for body copy; muted slate-gray (`#4A5568`, `mutedtext`) for italic dates, company lines, and tool lists; light gray (`#B0BCC8`, `rulegray`) for section horizontal rules and pipe separators.
- **Header:** Centered large bold name, bold pipe-separated headline, and smaller contact row with monochrome Font Awesome icons and literal printed text/links (phone, email, LinkedIn, GitHub).
- **Section order:**
  1. `PROFESSIONAL SUMMARY` (3–4 line concise paragraph)
  2. `CORE COMPETENCIES` (stacked unbulleted `\cvskill{Category}{Items}` lines)
  3. `WORK EXPERIENCE` (`\cvrole{Title}{Dates}{Company, Location}` with triangle bullets and **bolded quantitative metrics**)
  4. `KEY PROJECTS` (`\cvproject{Name}{Tools: ...}` with triangle bullets and bolded outcomes)
  5. `EDUCATION` (`\cvedu{Degree}{Institution, Location}{Dates}`)
  6. `CERTIFICATIONS` (`\cvcert{Name}{Year}` — leave Year empty if unverified; never invent years)
  7. `LANGUAGES KNOWN` (single line, pipe-separated)
  8. `ADDITIONAL INFORMATION` (achievements, availability, work authorization / location)
- **Bullets:** Use small slate-blue right-pointing triangles (`\cvbullet`) via `enumitem` with uniform `itemsep=2pt`. Never insert `\vspace` between `\item` lines.
- **Dates:** Format consistently (e.g., `Sep 2015 -- Present` or `2022 -- Present`).

## Known pitfalls

- On MiKTeX + Windows, `lualatex` requires running outside restricted sandboxes if MiKTeX registry/AppData access is blocked.
- Do not load `\usepackage[T1]{fontenc}` or `\usepackage[utf8]{inputenc}` under `lualatex`; `lato` uses `fontspec` (`TU` encoding), and forcing `T1` causes Lato to fall back to Computer Modern Roman.
- Use literal printed text alongside `\href` links so ATS text extraction captures email, LinkedIn, and GitHub URLs.
- Do not fabricate certification years or unverified metrics when populating `\cvcert` or bullet points.
