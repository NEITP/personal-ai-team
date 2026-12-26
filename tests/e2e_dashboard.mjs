import { spawn } from "node:child_process";
import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import process from "node:process";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright-core");

const PYTHON_BIN = process.env.PYTHON_BIN || (process.platform === "win32" ? "python" : "python3");
const SCREENSHOT_DIR = process.env.E2E_SCREENSHOT_DIR || "";

function waitForDashboardUrl(child, timeoutMs = 25000) {
  return new Promise((resolve, reject) => {
    let buffer = "";
    const timer = setTimeout(() => {
      reject(new Error("Timed out waiting for dashboard URL. Output:\n" + buffer));
    }, timeoutMs);

    function onData(chunk) {
      buffer += chunk.toString("utf8");
      const match = buffer.match(/http:\/\/127\.0\.0\.1:(\d+)/);
      if (match) {
        clearTimeout(timer);
        resolve(match[0]);
      }
    }

    child.stdout.on("data", onData);
    child.stderr.on("data", onData);
    child.once("exit", (code) => {
      clearTimeout(timer);
      reject(new Error(`Dashboard exited early with code ${code}. Output:\n${buffer}`));
    });
  });
}

async function waitForHealth(baseUrl, timeoutMs = 10000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    try {
      const res = await fetch(`${baseUrl}/api/health`);
      if (res.ok) {
        return await res.json();
      }
    } catch (_err) {
      // retry
    }
    await new Promise((r) => setTimeout(r, 150));
  }
  throw new Error("Dashboard /api/health did not respond in time.");
}

function assert(cond, msg) {
  if (!cond) {
    throw new Error("E2E ASSERTION FAILED: " + msg);
  }
}

function findBrowserExecutable() {
  const candidates = [
    process.env.CHROME_PATH,
    "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
    "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
    "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium-browser",
    "/usr/bin/chromium",
  ].filter(Boolean);
  for (const candidate of candidates) {
    if (fs.existsSync(candidate)) {
      return candidate;
    }
  }
  return undefined;
}

async function main() {
  if (SCREENSHOT_DIR) {
    fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
  }

  const child = spawn(
    PYTHON_BIN,
    ["-m", "orchestrator.main", "dashboard", "--demo", "--host", "127.0.0.1", "--port", "0"],
    { stdio: ["ignore", "pipe", "pipe"] }
  );

  let browser;
  try {
    const baseUrl = await waitForDashboardUrl(child);
    const health = await waitForHealth(baseUrl);
    assert(health.status === "ok" && health.workflow_count >= 4, `Unexpected health: ${JSON.stringify(health)}`);

    const executablePath = findBrowserExecutable();
    browser = await chromium.launch({ headless: true, ...(executablePath ? { executablePath } : {}) });
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();

    const consoleErrors = [];
    const pageErrors = [];
    const badResponses = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") {
        consoleErrors.push(msg.text());
      }
    });
    page.on("pageerror", (err) => pageErrors.push(String(err)));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        badResponses.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.goto(baseUrl, { waitUntil: "networkidle" });
    await page.waitForSelector(".wf-card");

    const kpiTotal = await page.textContent("#kpi-total");
    const kpiTamper = await page.textContent("#kpi-tamper");
    assert(Number(kpiTotal) >= 4, `Expected >=4 workflows, got ${kpiTotal}`);
    assert(kpiTamper.includes("TAMPER ALERT"), `Expected tamper alert text, got ${kpiTamper}`);

    // Select a SUCCESS + VERIFIED workflow first for clean desktop screenshot
    const verifiedCard = page.locator(".wf-card", { hasText: "SUCCESS" }).filter({ hasText: "VERIFIED" }).first();
    await verifiedCard.click();
    await page.waitForTimeout(250);
    const integrityText = await page.textContent("#detail-integrity");
    assert(integrityText.trim() === "VERIFIED", `Expected VERIFIED badge, got ${integrityText}`);

    // Live Re-verify SHA-256 button
    const verifyRespPromise = page.waitForResponse(
      (r) => r.url().includes("/verify") && r.status() === 200
    );
    await page.click("#btn-reverify");
    await verifyRespPromise;

    const desktopOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth + 1
    );
    assert(desktopOverflow, "Desktop horizontal overflow detected");

    if (SCREENSHOT_DIR) {
      await page.screenshot({ path: path.join(SCREENSHOT_DIR, "01-dashboard-dark-desktop.png"), fullPage: true });
    }

    // Select TAMPERED workflow and verify red mismatch UI
    const tamperedCard = page.locator(".wf-card", { hasText: "TAMPERED" }).first();
    await tamperedCard.click();
    await page.waitForTimeout(250);
    const tamperBadge = await page.textContent("#detail-integrity");
    assert(tamperBadge.trim() === "TAMPERED", `Expected TAMPERED badge, got ${tamperBadge}`);
    const layersText = await page.textContent("#integrity-layers");
    assert(layersText.includes("FAIL"), "Expected FAIL status in tampered workflow layers");

    if (SCREENSHOT_DIR) {
      await page.screenshot({ path: path.join(SCREENSHOT_DIR, "02-tamper-alert-desktop.png"), fullPage: true });
    }

    // Test status filter pill
    await page.locator(".filter-pill", { hasText: "PARTIAL" }).click();
    await page.waitForTimeout(200);
    const partialCount = await page.locator(".wf-card").count();
    assert(partialCount >= 1, "Expected >=1 PARTIAL workflow after filtering");
    await page.locator(".filter-pill", { hasText: "ALL" }).click();
    await page.waitForTimeout(200);

    // Light theme + Config & Policies drawer
    await page.click("#btn-theme");
    await page.click("#btn-config");
    await page.waitForTimeout(200);
    const theme = await page.getAttribute("html", "data-theme");
    assert(theme === "light", `Expected light theme, got ${theme}`);
    const cfgVisible = await page.locator("#config-drawer").isVisible();
    assert(cfgVisible, "Expected config drawer visible");

    if (SCREENSHOT_DIR) {
      await page.screenshot({ path: path.join(SCREENSHOT_DIR, "03-dashboard-light-desktop.png"), fullPage: true });
    }

    // Mobile viewport check
    await page.click("#btn-close-config");
    await page.click("#btn-theme");
    await page.setViewportSize({ width: 375, height: 812 });
    await page.waitForTimeout(250);
    const mobileOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth + 1
    );
    assert(mobileOverflow, "Mobile (375x812) horizontal overflow detected");

    if (SCREENSHOT_DIR) {
      await page.screenshot({ path: path.join(SCREENSHOT_DIR, "04-dashboard-mobile.png"), fullPage: true });
    }

    assert(consoleErrors.length === 0, `Console errors: ${consoleErrors.join(" | ")}`);
    assert(pageErrors.length === 0, `Page errors: ${pageErrors.join(" | ")}`);
    assert(badResponses.length === 0, `Bad responses: ${badResponses.join(" | ")}`);

    console.log("E2E_DASHBOARD_OK", JSON.stringify({
      baseUrl,
      workflows: Number(kpiTotal),
      partialCount,
      desktopOverflowOk: desktopOverflow,
      mobileOverflowOk: mobileOverflow,
      screenshots: Boolean(SCREENSHOT_DIR),
    }));
  } finally {
    if (browser) {
      await browser.close();
    }
    child.kill("SIGTERM");
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
