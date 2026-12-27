import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";
export const metadata: Metadata = { title:"VCP Intelligence | Indian Equity Research", description:"Deterministic VCP screening and source-backed equity research for NSE and BSE." };
export default function RootLayout({children}:{children:ReactNode}) { return <html lang="en"><body>{children}</body></html>; }
