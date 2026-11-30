import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import Link from "next/link";
import { Suspense } from "react";

import { MockBadge } from "@/components/MockBadge";

import "./globals.css";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin", "latin-ext"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin", "latin-ext"],
});

export const metadata: Metadata = {
  title: "Fon Araştırma ve Maruziyet Platformu",
  description: "KAP fon portföy raporları: çıkarım, inceleme ve look-through maruziyeti",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="tr" className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}>
      <body className="flex min-h-full flex-col bg-zinc-50 text-zinc-900">
        <header className="sticky top-0 z-20 border-b border-zinc-200 bg-white/90 backdrop-blur">
          <div className="mx-auto flex max-w-screen-2xl flex-wrap items-center gap-x-6 gap-y-2 px-6 py-3">
            <Link href="/" className="font-semibold tracking-tight">
              Fon Maruziyet Platformu
            </Link>
            <nav className="flex gap-4 text-sm text-zinc-600">
              <Link href="/" className="hover:text-zinc-900">
                Dokümanlar
              </Link>
              <Link href="/funds" className="hover:text-zinc-900">
                Fon maruziyeti
              </Link>
            </nav>
            <div className="ml-auto">
              <Suspense fallback={null}>
                <MockBadge />
              </Suspense>
            </div>
          </div>
        </header>
        <main className="mx-auto w-full max-w-screen-2xl flex-1 px-6 py-6">{children}</main>
      </body>
    </html>
  );
}
