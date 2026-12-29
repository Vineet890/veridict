import { ChangeEvent, FormEvent, useMemo, useRef, useState } from "react";
import { Plus, Save, Trash2, Upload } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  formatDecimalMoney,
  isValidPositiveDecimal,
  multiplyDecimalStrings,
  sumDecimalStrings,
} from "@/lib/money";

export interface PortfolioPosition {
  ticker: string;
  quantity: number;
  unit_price: number;
  currency: string;
}

export interface SavedPortfolio {
  name: string;
  positions: PortfolioPosition[];
  updated_at: string;
}

const STORAGE_KEY = "veridict-saved-portfolios-v1";

export function loadSavedPortfolios(): SavedPortfolio[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

export function savePortfoliosToStorage(list: SavedPortfolio[]) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(list));
  } catch {
    /* quota full or storage disabled */
  }
}

const MAX_CSV_BYTES = 128 * 1024;
const MAX_CSV_ROWS = 200;

function splitCsvRow(line: string): string[] {
  const fields: string[] = [];
  let current = "";
  let inQuotes = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (ch === '"') {
      if (inQuotes && line[i + 1] === '"') {
        current += '"';
        i++;
      } else {
        inQuotes = !inQuotes;
      }
    } else if (ch === "," && !inQuotes) {
      fields.push(current.trim());
      current = "";
    } else {
      current += ch;
    }
  }
  fields.push(current.trim());
  return fields;
}

export function parsePortfolioCsv(text: string): {
  positions: PortfolioPosition[];
  error: string | null;
} {
  if (text.length > MAX_CSV_BYTES) {
    return { positions: [], error: `CSV exceeds ${MAX_CSV_BYTES / 1024} KB limit.` };
  }
  const lines = text
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean);
  if (!lines.length) {
    return { positions: [], error: "CSV is empty." };
  }
  if (lines.length > MAX_CSV_ROWS + 1) {
    return { positions: [], error: `CSV exceeds maximum of ${MAX_CSV_ROWS} position rows.` };
  }
  const out: PortfolioPosition[] = [];
  for (let i = 0; i < lines.length; i++) {
    const cols = splitCsvRow(lines[i]);
    if (i === 0 && /^ticker$/i.test(cols[0] ?? "")) continue;
    const ticker = (cols[0] ?? "").toUpperCase();
    const quantity = Number(cols[1]);
    const unit_price = Number(cols[2]);
    const currency = (cols[3] || "USD").toUpperCase();
    if (!/^[A-Z0-9.-]{1,12}$/.test(ticker)) {
      return { positions: [], error: `Row ${i + 1}: invalid ticker "${cols[0] ?? ""}".` };
    }
    if (!Number.isFinite(quantity) || quantity <= 0) {
      return { positions: [], error: `Row ${i + 1}: quantity must be > 0.` };
    }
    if (!Number.isFinite(unit_price) || unit_price <= 0) {
      return { positions: [], error: `Row ${i + 1}: unit_price must be > 0.` };
    }
    if (!/^[A-Z]{3}$/.test(currency)) {
      return { positions: [], error: `Row ${i + 1}: currency must be 3-letter ISO code.` };
    }
    out.push({ ticker, quantity, unit_price, currency });
  }
  if (!out.length) {
    return { positions: [], error: "No valid position rows found in CSV." };
  }
  return { positions: out, error: null };
}

interface Props {
  headline: string;
  onHeadlineChange: (v: string) => void;
  portfolioName: string;
  onPortfolioNameChange: (v: string) => void;
  positions: PortfolioPosition[];
  onPositionsChange: (next: PortfolioPosition[]) => void;
  disabled?: boolean;
  submitting?: boolean;
  jobStatus?: string | null;
  onSubmit: (e: FormEvent) => void;
  onCancel: () => void;
  embedded?: boolean;
}

export function PortfolioEditor({
  headline,
  onHeadlineChange,
  portfolioName,
  onPortfolioNameChange,
  positions,
  onPositionsChange,
  disabled,
  submitting,
  jobStatus,
  onSubmit,
  onCancel,
  embedded = false,
}: Props) {
  const [saved, setSaved] = useState<SavedPortfolio[]>(() => loadSavedPortfolios());
  const [csvError, setCsvError] = useState<string | null>(null);
  const [ticker, setTicker] = useState("");
  const [qty, setQty] = useState("10");
  const [price, setPrice] = useState("100");
  const [ccy, setCcy] = useState("USD");
  const fileRef = useRef<HTMLInputElement | null>(null);

  const totalValueStr = useMemo(
    () =>
      sumDecimalStrings(
        positions.map((p) => multiplyDecimalStrings(p.quantity, p.unit_price, 2))
      ),
    [positions]
  );

  function addPosition() {
    const clean = ticker.trim().toUpperCase();
    const c = ccy.trim().toUpperCase() || "USD";
    if (
      !/^[A-Z0-9.-]{1,12}$/.test(clean) ||
      !isValidPositiveDecimal(qty) ||
      !isValidPositiveDecimal(price) ||
      !/^[A-Z]{3}$/.test(c)
    ) {
      setCsvError("Enter a valid ticker, positive quantity (<= 6 dp), positive price (<= 6 dp), and 3-letter currency.");
      return;
    }
    const q = Number(qty);
    const pr = Number(price);
    setCsvError(null);
    onPositionsChange([
      ...positions,
      { ticker: clean, quantity: q, unit_price: pr, currency: c },
    ]);
    setTicker("");
  }

  function removePosition(idx: number) {
    onPositionsChange(positions.filter((_, i) => i !== idx));
  }

  function handleSavePortfolio() {
    const name = portfolioName.trim();
    if (!name || positions.length === 0) {
      setCsvError("Name your portfolio and add at least one position to save.");
      return;
    }
    setCsvError(null);
    const entry: SavedPortfolio = {
      name,
      positions: [...positions],
      updated_at: new Date().toISOString(),
    };
    const next = [entry, ...saved.filter((s) => s.name !== name)];
    setSaved(next);
    savePortfoliosToStorage(next);
  }

  function handleLoadPortfolio(name: string) {
    const found = saved.find((s) => s.name === name);
    if (!found) return;
    onPortfolioNameChange(found.name);
    onPositionsChange([...found.positions]);
    setCsvError(null);
  }

  function handleDeleteSaved(name: string) {
    const next = saved.filter((s) => s.name !== name);
    setSaved(next);
    savePortfoliosToStorage(next);
  }

  function handleCsvFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      const { positions: parsed, error } = parsePortfolioCsv(String(reader.result || ""));
      if (error) {
        setCsvError(error);
      } else {
        setCsvError(null);
        onPositionsChange(parsed);
      }
    };
    reader.readAsText(file);
    e.target.value = "";
  }

  return (
    <form
      onSubmit={onSubmit}
      className={embedded ? "space-y-5" : "surface-sheet space-y-5 p-6"}
    >
      <div className={embedded ? "grid grid-cols-1 gap-4" : "grid grid-cols-1 gap-4 lg:grid-cols-12"}>
        <div className={embedded ? "space-y-1.5" : "space-y-1.5 lg:col-span-8"}>
          <label htmlFor="new-headline" className="micro-label block">
            Market event headline
          </label>
          <Input
            id="new-headline"
            value={headline}
            onChange={(e) => onHeadlineChange(e.target.value)}
            placeholder="e.g. Nvidia reports export restriction affecting shipments"
            maxLength={500}
            required
          />
        </div>
        <div className={embedded ? "space-y-1.5" : "space-y-1.5 lg:col-span-4"}>
          <label htmlFor="portfolio-name" className="micro-label block">
            Portfolio name
          </label>
          <Input
            id="portfolio-name"
            value={portfolioName}
            onChange={(e) => onPortfolioNameChange(e.target.value)}
            placeholder="My Book"
            maxLength={128}
            required
          />
        </div>
      </div>

      {/* Saved portfolios & CSV upload */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-4">
        <div className="flex flex-wrap items-center gap-2">
          <span className="micro-label">Positions ({positions.length})</span>
          <span className="mono text-[12px] text-muted-foreground">
            Book value {formatDecimalMoney(totalValueStr)}
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {saved.map((p) => (
            <div
              key={p.name}
              className="inline-flex items-center gap-1 rounded-[5px] border border-border bg-secondary/40 px-2 py-1 text-[11.5px]"
            >
              <button
                type="button"
                className="cursor-pointer font-medium text-foreground hover:underline"
                onClick={() => handleLoadPortfolio(p.name)}
              >
                {p.name}
              </button>
              <button
                type="button"
                aria-label={`Delete saved portfolio ${p.name}`}
                className="cursor-pointer text-muted-foreground hover:text-destructive"
                onClick={() => handleDeleteSaved(p.name)}
              >
                <Trash2 className="size-3" />
              </button>
            </div>
          ))}
          <input
            ref={fileRef}
            type="file"
            accept=".csv,text/csv"
            className="hidden"
            onChange={handleCsvFile}
          />
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => fileRef.current?.click()}
          >
            <Upload className="size-3.5" />
            Import CSV
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={handleSavePortfolio}
          >
            <Save className="size-3.5" />
            Save book
          </Button>
        </div>
      </div>

      {/* Add row */}
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-12">
        <Input
          placeholder="Ticker (e.g. NVDA)"
          value={ticker}
          onChange={(e) => setTicker(e.target.value.toUpperCase())}
          className="sm:col-span-3"
          aria-label="Position ticker"
        />
        <Input
          type="number"
          min="0.0001"
          step="any"
          placeholder="Qty"
          value={qty}
          onChange={(e) => setQty(e.target.value)}
          className="sm:col-span-3"
          aria-label="Position quantity"
        />
        <Input
          type="number"
          min="0.01"
          step="any"
          placeholder="Unit price"
          value={price}
          onChange={(e) => setPrice(e.target.value)}
          className="sm:col-span-3"
          aria-label="Position unit price"
        />
        <div className="flex gap-2 sm:col-span-3">
          <Input
            placeholder="USD"
            maxLength={3}
            value={ccy}
            onChange={(e) => setCcy(e.target.value.toUpperCase())}
            className="w-20"
            aria-label="Position currency"
          />
          <Button type="button" variant="outline" size="sm" onClick={addPosition} className="flex-1">
            <Plus className="size-3.5" />
            Add
          </Button>
        </div>
      </div>

      {csvError && (
        <p className="text-[12px] text-destructive" role="alert">
          {csvError}
        </p>
      )}

      {positions.length > 0 ? (
        <div className="overflow-x-auto border-t border-border">
          <table className="data-table min-w-[480px]">
            <thead>
              <tr>
                <th>Ticker</th>
                <th className="text-right">Quantity</th>
                <th className="text-right">Unit price (user-provided)</th>
                <th className="text-right">Notional</th>
                <th className="w-12" />
              </tr>
            </thead>
            <tbody>
              {positions.map((pos, idx) => (
                <tr key={`${pos.ticker}-${idx}`}>
                  <td className="mono font-medium text-foreground">{pos.ticker}</td>
                  <td className="num text-muted-foreground">{pos.quantity}</td>
                  <td className="num text-muted-foreground">
                    {pos.unit_price.toFixed(2)} {pos.currency}
                  </td>
                  <td className="num text-foreground">
                    {formatDecimalMoney(
                      multiplyDecimalStrings(pos.quantity, pos.unit_price, 2),
                      pos.currency
                    )}
                  </td>
                  <td className="text-right">
                    <button
                      type="button"
                      onClick={() => removePosition(idx)}
                      aria-label={`Remove ${pos.ticker}`}
                      className="cursor-pointer text-muted-foreground hover:text-destructive"
                    >
                      <Trash2 className="size-3.5" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="text-[12.5px] text-muted-foreground">
          Add positions above or import a CSV with columns{" "}
          <span className="mono text-[11.5px]">ticker,quantity,unit_price,currency</span>.
        </p>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-4">
        <p className="text-[11.5px] text-muted-foreground">
          {jobStatus
            ? jobStatus
            : "Prices are user-provided (not market data). Delayed Stooq quotes are off by default; no live execution occurs."}
        </p>
        <div className="flex gap-2">
          <Button
            type="submit"
            size="sm"
            disabled={disabled || submitting || positions.length === 0}
          >
            {submitting ? "Running…" : "Run investigation"}
          </Button>
          <Button type="button" variant="outline" size="sm" onClick={onCancel}>
            Cancel
          </Button>
        </div>
      </div>
    </form>
  );
}
