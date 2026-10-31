import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";
import "./globals.css";

// Self-hosted (SIL OFL, see app/fonts/OFL.txt) — no request to Google at build or run time.
const figtree = localFont({ src: "./fonts/Figtree-Variable.ttf", variable: "--font-figtree", weight: "300 900", display: "swap" });

export const metadata: Metadata = {
  title: "Finsight",
  description: "Your money, clearly.",
  icons: { icon: "/icon.svg" },
};
export const viewport: Viewport = { width: "device-width", initialScale: 1, viewportFit: "cover" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en-MY" className={figtree.variable}>
      <body className="min-h-dvh">{children}</body>
    </html>
  );
}
