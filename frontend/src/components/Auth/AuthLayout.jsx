import React from 'react';
import DataLensLogo from '../Brand/DataLensLogo';

/* The four rows of the "Global Sales & Operations" sample dataset. */
const EXAMPLE_ROWS = [
  { row: 1, country: 'USA', product: 'Laptop', sales: '1,200' },
  { row: 2, country: 'USA', product: 'Phone', sales: '800' },
  { row: 3, country: 'Egypt', product: 'Laptop', sales: '900', cited: true },
  { row: 4, country: 'Egypt', product: 'Phone', sales: '600', cited: true },
];

const FEATURES = [
  ['Exact statistics', 'Distributions, cardinality and outliers are computed from your rows, not guessed by a model'],
  ['Answers that cite their rows', 'The copilot stays inside your active filters and shows which rows it used'],
  ['Private by account', 'Passwords are hashed with Argon2id and sessions rotate'],
];

/**
 * Frame of every signed-out page.
 * Desktop: an example answer with its cited rows next to the form. Mobile: the form alone.
 */
export default function AuthLayout({ children, title, subtitle }) {
  return (
    <div className="min-h-screen w-full bg-surface-bg text-content-primary flex flex-col lg:flex-row relative overflow-hidden">
      <aside className="hidden lg:flex lg:w-1/2 xl:w-5/12 flex-col gap-12 p-12 xl:p-16 border-r border-surface-border bg-surface-card/40">
        <DataLensLogo size="lg" variant="full" />

        <div className="my-auto space-y-10">
          <div className="space-y-4">
            <h2 className="text-3xl xl:text-4xl font-medium tracking-tight text-content-primary leading-[1.15] text-balance">
              Ask your spreadsheet a question, see{' '}
              <span className="text-brand-400">the rows behind the answer</span>
            </h2>
            <p className="text-sm leading-relaxed text-content-secondary max-w-md">
              Upload a CSV or Excel file to get its statistics, then query it in plain language.
            </p>
          </div>

          <figure
            aria-label="Example question answered from four rows of sales data"
            className="rounded-xl border border-surface-border bg-surface-card p-5"
          >
            <p className="text-sm text-content-secondary">How much did Egypt sell?</p>
            <p className="mt-1 text-[28px] leading-9 font-medium tabular-nums text-content-primary">
              1,500 <span className="text-sm font-normal text-content-muted">from rows 3 and 4</span>
            </p>
            <table className="mt-4 w-full text-left font-mono text-xs tabular-nums">
              <thead className="text-content-muted">
                <tr className="border-b border-surface-border">
                  <th className="w-12 px-2 py-2 font-normal">Row</th>
                  <th className="px-2 py-2 font-normal">Country</th>
                  <th className="px-2 py-2 font-normal">Product</th>
                  <th className="px-2 py-2 text-right font-normal">Sales</th>
                </tr>
              </thead>
              <tbody>
                {EXAMPLE_ROWS.map(({ row, country, product, sales, cited }) => (
                  <tr key={row} className={cited ? 'bg-brand-400/10 text-content-primary' : 'text-content-muted'}>
                    <td className={`px-2 py-2 ${cited ? 'text-brand-400' : ''}`}>{row}</td>
                    <td className="px-2 py-2">{country}</td>
                    <td className="px-2 py-2">{product}</td>
                    <td className="px-2 py-2 text-right">{sales}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </figure>

          <dl className="space-y-4">
            {FEATURES.map(([name, detail]) => (
              <div key={name}>
                <dt className="heading-xs">{name}</dt>
                <dd className="body-xs">{detail}</dd>
              </div>
            ))}
          </dl>
        </div>
      </aside>

      <main className="w-full lg:w-1/2 xl:w-7/12 flex-1 flex flex-col justify-center items-center p-4 sm:p-8 md:p-12 relative overflow-y-auto">
        <header className="lg:hidden w-full max-w-md mb-8 flex justify-center">
          <DataLensLogo size="lg" variant="full" />
        </header>

        <div className="w-full max-w-md p-6 sm:p-8 rounded-xl bg-surface-card border border-surface-border">
          <div className="mb-6">
            <h1 className="text-xl sm:text-2xl font-medium text-content-primary tracking-tight">{title}</h1>
            {subtitle && <p className="text-sm text-content-secondary mt-2">{subtitle}</p>}
          </div>
          {children}
        </div>
      </main>
    </div>
  );
}
