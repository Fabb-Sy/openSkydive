/** Button icons as SVG paths on a 12 px grid, so they sit centred where a font character would sit on its baseline. */
export type IconName = "expand" | "collapse" | "dismiss" | "mic";

const PATHS: Record<IconName, string> = {
  expand: "M2.5 4.5 6 8l3.5-3.5",
  collapse: "M2.5 7.5 6 4l3.5 3.5",
  dismiss: "M3 3l6 6M9 3 3 9",
  mic: "M6 1.5c.83 0 1.5.67 1.5 1.5v2.8a1.5 1.5 0 0 1-3 0V3c0-.83.67-1.5 1.5-1.5ZM2.8 5.8a3.2 3.2 0 0 0 6.4 0M6 9v1.6",
};

const SVG = "http://www.w3.org/2000/svg";

export function icon(name: IconName): SVGSVGElement {
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", "0 0 12 12");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", "glyph");
  const path = document.createElementNS(SVG, "path");
  path.setAttribute("d", PATHS[name]);
  svg.append(path);
  return svg;
}
