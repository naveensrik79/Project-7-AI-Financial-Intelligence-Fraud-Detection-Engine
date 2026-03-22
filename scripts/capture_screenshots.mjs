/**
 * FinShield AI — Dashboard Screenshot Capture
 * ============================================
 * Captures screenshots of every major dashboard page using Playwright.
 * Saves PNGs to docs/screenshots/ for documentation and repo reference.
 *
 * Prerequisites:
 *   cd frontend && npm install && npm run build (or dev server on :3001)
 *   cd backend  && python seed.py && python scripts/seed_supabase_bulk.py
 *   npx playwright install chromium
 *
 * Usage:
 *   node scripts/capture_screenshots.mjs
 *   # Or via Make:
 *   make screenshots
 */

import { chromium } from "playwright";
import { existsSync, mkdirSync } from "fs";
import { join, dirname } from "path";
import { fileURLToPath } from "url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const ROOT      = join(__dirname, "..");
const OUT_DIR   = join(ROOT, "docs", "screenshots");
const BASE_URL  = process.env.FINSHIELD_URL || "http://localhost:3001";
const API_URL   = process.env.API_URL        || "http://localhost:8000/api/v1";

if (!existsSync(OUT_DIR)) mkdirSync(OUT_DIR, { recursive: true });

// ── Pages to capture ──────────────────────────────────────────────────────────
const PAGES = [
  { name: "01_login",            path: "/login",                           auth: false, wait: 1000 },
  { name: "02_dashboard",        path: "/dashboard",                       auth: true,  wait: 3000 },
  { name: "03_transactions",     path: "/transactions",                    auth: true,  wait: 2000 },
  { name: "04_fraud_alerts",     path: "/fraud-alerts",                    auth: true,  wait: 2000 },
  { name: "05_cases",            path: "/cases",                           auth: true,  wait: 2000 },
  { name: "06_risk_scoring",     path: "/risk-scoring",                    auth: true,  wait: 2000 },
  { name: "07_analytics",        path: "/analytics",                       auth: true,  wait: 3000 },
  { name: "08_reports",          path: "/reports",                         auth: true,  wait: 2000 },
  { name: "09_rules_engine",     path: "/rules-engine",                    auth: true,  wait: 2000 },
  { name: "10_ml_registry",      path: "/ml-registry",                     auth: true,  wait: 2000 },
  { name: "11_entities",         path: "/entities",                        auth: true,  wait: 2000 },
  { name: "12_network_graph",    path: "/network-graph",                   auth: true,  wait: 4000 },
  { name: "13_watchlists",       path: "/watchlists",                      auth: true,  wait: 2000 },
  { name: "14_settings",         path: "/settings",                        auth: true,  wait: 2000 },
  { name: "15_admin",            path: "/admin",                           auth: true,  wait: 2000 },
  // Mobile viewport
  { name: "16_dashboard_mobile", path: "/dashboard", viewport: { width: 390, height: 844 }, auth: true, wait: 3000 },
];

// ── Auth helper ───────────────────────────────────────────────────────────────
async function login(page) {
  await page.goto(`${BASE_URL}/login`, { waitUntil: "networkidle" });
  // Try to find email/password fields
  const emailSel   = 'input[type="email"], input[name="email"], input[placeholder*="email" i]';
  const passSel    = 'input[type="password"]';
  const submitSel  = 'button[type="submit"], button:has-text("Sign in"), button:has-text("Login")';

  try {
    await page.waitForSelector(emailSel, { timeout: 5000 });
    await page.fill(emailSel,  "admin@finshield.ai");
    await page.fill(passSel,   "Admin123!@#");
    await page.click(submitSel);
    await page.waitForNavigation({ waitUntil: "networkidle", timeout: 10000 }).catch(() => {});
  } catch {
    // If no login form, assume token auth or public access — continue
    console.warn("  ⚠ Login form not found — proceeding without auth");
  }
}

// ── Main ─────────────────────────────────────────────────────────────────────
(async () => {
  console.log("FinShield AI — Screenshot Capture");
  console.log(`Base URL: ${BASE_URL}`);
  console.log(`Output:   ${OUT_DIR}\n`);

  const browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    colorScheme: "dark",
    deviceScaleFactor: 1.5,
    locale: "en-US",
    // Inject auth token from localStorage after login
    storageState: undefined,
  });

  const authPage = await context.newPage();
  console.log("Logging in…");
  await login(authPage);
  // Persist cookies/localStorage for subsequent pages
  const state = await context.storageState();
  await authPage.close();

  // Re-create context with stored auth state
  const authContext = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    colorScheme: "dark",
    deviceScaleFactor: 1.5,
    locale: "en-US",
    storageState: state,
  });

  let success = 0;
  let failed  = 0;

  for (const spec of PAGES) {
    const ctx = spec.viewport
      ? await browser.newContext({ viewport: spec.viewport, colorScheme: "dark", storageState: state })
      : authContext;

    const page = await ctx.newPage();
    const url  = `${BASE_URL}${spec.path}`;
    const file = join(OUT_DIR, `${spec.name}.png`);

    try {
      process.stdout.write(`  Capturing ${spec.name} … `);
      await page.goto(url, { waitUntil: "networkidle", timeout: 20000 });
      await page.waitForTimeout(spec.wait ?? 1500);

      // Hide any cookie banners / tooltips
      await page.evaluate(() => {
        document.querySelectorAll("[data-cookie-banner], .cookie-banner").forEach(el => el.remove());
      });

      await page.screenshot({ path: file, fullPage: false });
      console.log(`✓ saved`);
      success++;
    } catch (err) {
      console.log(`✗ ${err.message.split("\n")[0]}`);
      failed++;
    } finally {
      await page.close();
      if (spec.viewport) await ctx.close();
    }
  }

  await authContext.close();
  await browser.close();

  console.log(`\nDone: ${success} captured, ${failed} failed`);
  console.log(`Screenshots saved to: docs/screenshots/`);
  process.exit(failed > PAGES.length / 2 ? 1 : 0);
})();
