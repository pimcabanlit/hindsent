import "./globals.css";

import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";
import type { ReactNode } from "react";

// Served from our own address, so no visitor's browser calls a font company.
const title = localFont({
  src: "../node_modules/@fontsource-variable/grandstander/files/grandstander-latin-wght-normal.woff2",
  weight: "100 900",
  variable: "--font-grandstander",
});
const text = localFont({
  src: "../node_modules/@fontsource-variable/nunito-sans/files/nunito-sans-latin-wght-normal.woff2",
  weight: "200 1000",
  variable: "--font-nunito-sans",
});

export const metadata: Metadata = {
  title: "Practice inbox · Hindsent",
  description: "The invented mailbox where Fleur, an inbox agent, learns what to keep.",
};

export const viewport: Viewport = { themeColor: "#cbeae4" };

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={`${title.variable} ${text.variable}`}>
      <body className="bg-background font-sans text-base text-foreground antialiased">{children}</body>
    </html>
  );
}
