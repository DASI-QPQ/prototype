// Icon SVG nội tuyến (nét 1.9, kiểu lucide), không thêm thư viện. Luôn đi kèm nhãn ở aria-label của phần tử cha.
function Svg({ children, ...rest }) {
  return (
    <svg className="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9"
         strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false" {...rest}>
      {children}
    </svg>
  );
}

export const FolderIcon = () => (
  <Svg><path d="M3 7.5A1.5 1.5 0 0 1 4.5 6H9l2 2h8.5A1.5 1.5 0 0 1 21 9.5v8a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 17.5z" /></Svg>
);

export const SunIcon = () => (
  <Svg><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41" /></Svg>
);

export const MoonIcon = () => (
  <Svg><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9" /></Svg>
);

export const ChevronIcon = () => (
  <Svg><path d="m9 18 6-6-6-6" /></Svg>
);

export const BackIcon = () => (
  <Svg><path d="m15 18-6-6 6-6" /></Svg>
);

export const DownIcon = () => (
  <Svg><path d="m6 9 6 6 6-6" /></Svg>
);

const paths = {
  menu: "M4 6h16M4 12h16M4 18h16",
  close: "M6 6l12 12M18 6 6 18",
  panel: "M3 4h18v16H3zM9 4v16",
  overview: "M3 3h7v9H3zM14 3h7v5h-7zM3 16h7v5H3zM14 12h7v9h-7z",
  findings: "M12 3 2 20h20L12 3ZM12 9v4m0 3v.3",
  plan: "M6 5H4v16h16V5h-2M9 3h6v4H9zM8 12l2 2 5-5M8 18h8",
  claims: "M5 3h10l4 4v14H5zM14 3v5h5M9 12h6m-6 4h4",
  evidence: "M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l2-2",
  artifacts: "m3 7 9-4 9 4-9 4-9-4Zm0 0v10l9 4 9-4V7m-9 4v10",
  history: "M3 5v5h5M3 10a9 9 0 1 1 1 7m8-10v5l3 2",
  evaluation: "M4 3v17h17M9 15v-4m5 4V5m5 10V8",
  settings: "M3 7h5m4 0h9M3 17h10m4 0h4M8 7a2 2 0 1 0 4 0 2 2 0 1 0-4 0m5 10a2 2 0 1 0 4 0 2 2 0 1 0-4 0",
  behind: "m3 6 7 7 4-4 7 8m-6 0h6v-6",
  ahead: "m3 18 7-7 4 4 7-8m-6 0h6v6",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6",
  arrow: "M4 12h16m-6-6 6 6-6 6",
  chevron: "m9 6 6 6-6 6",
};

export function Icon({ name }) {
  return <Svg><path d={paths[name]} /></Svg>;
}
