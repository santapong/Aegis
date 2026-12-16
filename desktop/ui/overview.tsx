import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { format, startOfMonth, endOfMonth, addMonths, isSameMonth } from "date-fns";
import { ArrowDownLeft, ArrowRight, ArrowUpRight, ChevronLeft, ChevronRight, Plus, ReceiptText, Wallet } from "lucide-react";
import { transactionsAPI } from "@/lib/api";
import Link from "./navigation";

type Summary = {
  total_income: number; total_expenses: number; net: number; count: number; by_category: Record<string, number>;
};

const palette = ["#41785b", "#ce8b41", "#729b98", "#bc6a53", "#8a85a6", "#babca7"];

export default function Overview({ currency }: { currency: string }) {
  const [month, setMonth] = useState(() => startOfMonth(new Date()));
  const now = new Date();
  const current = isSameMonth(month, now);
  const start = format(month, "yyyy-MM-dd");
  const end = format(current ? now : endOfMonth(month), "yyyy-MM-dd");
  const formatter = new Intl.NumberFormat("en", { style: "currency", currency,
    currencyDisplay: "narrowSymbol", minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const money = (value: number) => formatter.format(value);
  const overview = useQuery({
    queryKey: ["personal-month", start, end],
    queryFn: async () => {
      const [totals, entries] = await Promise.all([
        transactionsAPI.summary(start, end) as Promise<Summary>,
        transactionsAPI.list({ start_date: start, end_date: end, limit: "6" }),
      ]);
      return { totals, entries };
    },
  });
  const { totals, entries } = overview.data || {};
  const categories = Object.entries(totals?.by_category || {}).sort((a, b) => b[1] - a[1]);
  const displayed = categories.slice(0, 5);
  if (categories.length > 5) displayed.push(["Other categories", categories.slice(5).reduce((sum, [, n]) => sum + n, 0)]);
  let offset = 0;
  return <div className="d-overview">
    <header className="d-overview-head">
      <div><h1>Overview</h1>
        <div className="d-month">
          <button aria-label="Previous month" onClick={() => setMonth(addMonths(month, -1))}><ChevronLeft size={15}/></button>
          <span>{format(month, "MMMM yyyy")}</span>
          <button aria-label="Next month" disabled={current} onClick={() => setMonth(addMonths(month, 1))}><ChevronRight size={15}/></button>
          {current ? <small>Through {format(now, "d MMM")}</small> : <button className="d-current" onClick={() => setMonth(startOfMonth(now))}>This month</button>}
        </div>
      </div>
      <Link className="d-primary" href="/transactions?new=1"><Plus size={17} /> Add transaction</Link>
    </header>
    {overview.isError ? <div className="d-wait" role="alert">
      <p>Couldn’t read this month’s ledger.</p><button className="d-secondary" onClick={() => overview.refetch()}>Try again</button>
    </div> : !totals || !entries ? <p className="d-wait">Reading transactions…</p> : <>
      <section className="d-totals" aria-label="Month totals">
        <div className="d-net">
          <span>Net this month</span>
          <strong>{money(totals.net)}</strong>
          <small>Income minus expenses</small>
        </div>
        <div className="d-total">
          <span><span className="flow up"><ArrowDownLeft size={17}/></span> Income</span>
          <strong>{money(totals.total_income)}</strong>
          <small>Recorded in {format(month, "MMMM")}</small>
        </div>
        <div className="d-total">
          <span><span className="flow down"><ArrowUpRight size={17}/></span> Expenses</span>
          <strong>{money(totals.total_expenses)}</strong>
          <small>Recorded in {format(month, "MMMM")}</small>
        </div>
      </section>

      <div className="d-ledger-grid">
        <section className="d-recent">
          <header><h2>Recent transactions</h2><Link href="/transactions">View all <ArrowRight size={14} /></Link></header>
          {entries.length ? <ul>{entries.map(item => <li key={item.id}>
            {item.type === "income" ? <span className="flow up"><ArrowDownLeft size={18}/></span> :
              <span className="flow down"><ArrowUpRight size={18}/></span>}
            <div><b>{item.description || item.category}</b>
              <small>{format(new Date(item.date + "T12:00:00"), "d MMM")}{item.description && "  ·  " + item.category}</small>
            </div>
            <strong className={item.type}>{item.type === "income" ? "+" : "−"}{money(item.amount)}</strong>
          </li>)}</ul> : <div className="d-blank">
            <ReceiptText size={32} strokeWidth={1.5}/>
            <h3>{current ? "Start your ledger" : "No transactions in " + format(month, "MMMM")}</h3>
            <p>{current ? "Add your first entry or import a CSV from Transactions." : "Use the arrows above to check another month."}</p>
            <Link href="/transactions" className="d-secondary">Open transactions</Link>
          </div>}
        </section>
        <section>
          <header><h2>Spending</h2><Link href="/reports">Reports <ArrowRight size={14} /></Link></header>
          {displayed.length ? <>
            <svg className="d-ring" viewBox="0 0 140 140" role="img" aria-label="Spending by category">
              {displayed.map(([, value], i) => {
                const share = 100 * value / totals.total_expenses;
                const startAt = offset; offset += share;
                return <circle key={i} cx="70" cy="70" r="58" fill="none" strokeWidth="15" pathLength="100"
                  stroke={palette[i]} strokeDasharray={share + " " + (100 - share)} strokeDashoffset={-startAt}
                  transform="rotate(-90 70 70)" />;
              })}
              <text x="70" y="70" textAnchor="middle" fontSize="22" fontWeight="700">{categories.length}</text>
              <text x="70" y="86" textAnchor="middle" fontSize="10">{categories.length === 1 ? "category" : "categories"}</text>
            </svg>
            <ul className="d-categories">{displayed.map(([label, value], i) => <li key={i}>
              <i style={{ background: palette[i] }} /><span>{label}</span><strong>{money(value)}</strong>
            </li>)}</ul>
          </> : <div className="d-blank">
            <Wallet size={32} strokeWidth={1.5}/><h3>No expenses yet</h3>
            <p>See where your money goes as you record expenses.</p>
            <Link href="/budgets" className="d-secondary">Set a budget</Link>
          </div>}
        </section>
      </div>
    </>}
  </div>;
}
