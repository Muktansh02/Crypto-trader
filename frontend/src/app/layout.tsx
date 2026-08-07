import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = {
  title: "Crypto Trader — CoinDCX Connection",
  description: "Phase 4: CoinDCX connection & read-only market-data dashboard.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <div className="min-h-screen flex flex-col">
          <header className="border-b border-slate-800 px-6 py-4 flex items-center justify-between">
            <span className="font-semibold text-lg">Crypto Trader</span>
            <nav className="flex gap-4 text-sm text-slate-300">
              <Link href="/dashboard" className="hover:text-white">
                Dashboard
              </Link>
              <Link href="/exchange" className="hover:text-white">
                Exchange Connection
              </Link>
            </nav>
          </header>
          <main className="flex-1 px-6 py-8 max-w-5xl w-full mx-auto">{children}</main>
          <footer className="border-t border-slate-800 px-6 py-3 text-xs text-slate-500">
            Demo/Forward-Test/Live trading controls are not available in this phase — read-only
            connectivity and market data only.
          </footer>
        </div>
      </body>
    </html>
  );
}
