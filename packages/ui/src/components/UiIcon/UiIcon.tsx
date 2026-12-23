import type { CSSProperties } from "react";

/** Self-authored line icons (24×24 grid, stroke-based) for the rebuilt pages. */
export type IconName =
  | "play" | "pause" | "plus" | "search" | "trash" | "download" | "upload" | "chevron-down" | "chevron-right" | "chevron-left"
  | "x" | "check" | "alert" | "info" | "spinner" | "edit" | "refresh" | "file" | "clock" | "layers" | "message" | "database"
  | "save" | "external" | "copy" | "book" | "folder" | "more" | "filter" | "arrow-up" | "arrow-down" | "sliders" | "list" | "settings" | "undo" | "zap"
  | "minimize" | "maximize" | "restore" | "window-close" | "eye" | "eye-off";

const PATHS: Record<IconName, string[]> = {
  play: ["M7 4l13 8-13 8z"],
  eye: ["M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z", "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z"],
  "eye-off": ["M3 3l18 18", "M10.6 5.1A10 10 0 0 1 12 5c6.4 0 10 7 10 7a17 17 0 0 1-3.2 4.1", "M6.6 6.6A17 17 0 0 0 2 12s3.6 7 10 7a9.8 9.8 0 0 0 5.4-1.6", "M9.9 9.9a3 3 0 0 0 4.2 4.2"],
  pause: ["M8 4v16", "M16 4v16"],
  plus: ["M12 5v14", "M5 12h14"],
  search: ["M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14z", "m20 20-4-4"],
  trash: ["M4 7h16", "M9 7V4h6v3", "M6 7l1 13h10l1-13", "M10 11v6", "M14 11v6"],
  download: ["M12 4v11", "m7 11 5 5 5-5", "M5 20h14"],
  upload: ["M12 20V9", "m7 13 5-5 5 5", "M5 4h14"],
  "chevron-down": ["m6 9 6 6 6-6"],
  "chevron-right": ["m9 6 6 6-6 6"],
  "chevron-left": ["m15 6-6 6 6 6"],
  x: ["m6 6 12 12", "m18 6-12 12"],
  check: ["m5 12 5 5 9-10"],
  alert: ["M12 4 2 20h20z", "M12 10v5", "M12 17.5h.01"],
  info: ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z", "M12 11v5", "M12 8h.01"],
  spinner: ["M12 3a9 9 0 1 0 9 9"],
  edit: ["M4 20h4L19 9l-4-4L4 16z", "m13 7 4 4"],
  refresh: ["M20 12a8 8 0 1 1-2.3-5.6", "M20 4v5h-5"],
  file: ["M6 3h8l5 5v13H6z", "M14 3v5h5"],
  clock: ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z", "M12 7v5l3 2"],
  layers: ["m12 3 9 5-9 5-9-5z", "m3 13 9 5 9-5"],
  message: ["M4 5h16v11H9l-5 4z"],
  database: ["M4 6c0-2 16-2 16 0s-16 2-16 0z", "M4 6v12c0 2 16 2 16 0V6", "M4 12c0 2 16 2 16 0"],
  save: ["M5 3h11l3 3v15H5z", "M8 3v6h8V3", "M8 21v-7h8v7"],
  undo: ["m9 4-5 5 5 5", "M4 9h10a5 5 0 0 1 0 10h-2"],
  zap: ["M13 2 3 14h9l-1 8 10-12h-9l1-8z"],
  external: ["M14 4h6v6", "M20 4 10 14", "M18 14v6H4V6h6"],
  copy: ["M9 9h11v11H9z", "M5 15H4V4h11v1"],
  book: ["M4 5c3-1 6-1 8 1 2-2 5-2 8-1v14c-3-1-6-1-8 1-2-2-5-2-8-1z", "M12 6v14"],
  folder: ["M3 6h6l2 2h10v11H3z"],
  more: ["M5 12h.01", "M12 12h.01", "M19 12h.01"],
  filter: ["M3 5h18l-7 8v6l-4 2v-8z"],
  "arrow-up": ["M12 19V5", "m6 11 6-6 6 6"],
  "arrow-down": ["M12 5v14", "m6 13 6 6 6-6"],
  sliders: ["M4 6h10", "M18 6h2", "M4 12h4", "M12 12h8", "M4 18h12", "M20 18h0", "M16 4v4", "M10 10v4", "M18 16v4"],
  settings: [
    "M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z",
    "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
  ],
  list: ["M8 6h12", "M8 12h12", "M8 18h12", "M4 6h.01", "M4 12h.01", "M4 18h.01"],
  /* Window caption family: 15px render of the 24 grid (scale 0.625, stroke 1.6 = 1px). All
     centre lines sit on the 15px pixel-centre grid (5.6 / 8.8 / 12 / 15.2 / 18.4) so every
     straight edge is a crisp 1px; all four share the same compact 9px optical box. */
  minimize: ["M5.6 12h12.8"],
  maximize: ["M5.6 5.6h12.8v12.8H5.6z"],
  restore: ["M8.8 8.8h9.6v9.6H8.8z", "M15.2 5.6H5.6v9.6"],
  "window-close": ["M5.6 5.6l12.8 12.8", "M18.4 5.6 5.6 18.4"],
};

export type UiIconProps = { name: IconName; className?: string; style?: CSSProperties };

/** One inline SVG icon; color follows currentColor. */
export function UiIcon({ name, className, style }: UiIconProps) {
  return (
    <svg className={className ? `icon ${className}` : "icon"} viewBox="0 0 24 24" aria-hidden="true" focusable="false" style={style}>
      {PATHS[name].map((d) => (
        <path key={d} d={d} />
      ))}
    </svg>
  );
}
