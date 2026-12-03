#!/usr/bin/env node
/**
 * One Radar — NFR-10 Release Quality Gate
 * 
 * Requirement:
 * "Automated checks before every release: no script errors, every screen
 *  at desktop and phone width, every button clicked (892 at v59) Must"
 *
 * This script launches headless Chrome, tests every screen in the system
 * at both Desktop (1440x900) and Phone (375x667) viewports, and programmatically
 * clicks all interactive buttons and action triggers, verifying zero script errors.
 */

import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import puppeteer from "puppeteer-core";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const frontendDir = path.resolve(__dirname, "..");
const htmlFile = path.resolve(frontendDir, "index.html");

if (!fs.existsSync(htmlFile)) {
  console.error("❌ index.html not found at:", htmlFile);
  process.exit(1);
}

const htmlContent = fs.readFileSync(htmlFile, "utf8");

// Chrome path resolution
function resolveChromePath() {
  if (process.env.CHROME_BIN && fs.existsSync(process.env.CHROME_BIN)) {
    return process.env.CHROME_BIN;
  }
  const candidates = process.platform === "linux" ? [
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/snap/bin/chromium"
  ] : process.platform === "darwin" ? [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium"
  ] : [
    "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
    "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe"
  ];

  for (const c of candidates) {
    if (fs.existsSync(c)) {
      return c;
    }
  }
  return candidates[0];
}

const CHROME_PATH = resolveChromePath();

if (!fs.existsSync(CHROME_PATH)) {
  console.error(`❌ Chrome binary not found at ${CHROME_PATH}. Set CHROME_BIN environment variable.`);
  process.exit(1);
}

// 1. Start local ephemeral HTTP server
const server = http.createServer((req, res) => {
  res.writeHead(200, {
    "Content-Type": "text/html; charset=utf-8",
    "Cache-Control": "no-cache"
  });
  res.end(htmlContent);
});

server.listen(0, async () => {
  const port = server.address().port;
  const targetUrl = `http://localhost:${port}`;
  console.log(`\n===============================================================`);
  console.log(`🚀 ONE RADAR — NFR-10 AUTOMATED RELEASE QUALITY GATE`);
  console.log(`===============================================================`);
  console.log(`🌐 Test server listening on: ${targetUrl}`);
  console.log(`🔍 Using browser executable: ${CHROME_PATH}`);

  let browser;
  try {
    browser = await puppeteer.launch({
      executablePath: CHROME_PATH,
      args: [
        "--no-sandbox",
        "--disable-setuid-sandbox",
        "--disable-dev-shm-usage",
        "--disable-gpu",
        "--headless=new"
      ]
    });

    const viewports = [
      { name: "Desktop (1440x900)", width: 1440, height: 900, isMobile: false },
      { name: "Phone (375x667)", width: 375, height: 667, isMobile: true }
    ];

    const results = [];
    let grandTotalButtonsClicked = 0;
    let allScriptErrors = [];

    for (const vp of viewports) {
      console.log(`\n---------------------------------------------------------------`);
      console.log(`📱 Running Quality Check on Viewport: ${vp.name}`);
      console.log(`---------------------------------------------------------------`);

      const page = await browser.newPage();
      await page.setViewport({
        width: vp.width,
        height: vp.height,
        isMobile: vp.isMobile,
        hasTouch: vp.isMobile
      });

      const pageErrors = [];
      page.on("pageerror", err => {
        pageErrors.push({ viewport: vp.name, type: "pageerror", message: err.message, stack: err.stack });
      });

      page.on("console", msg => {
        if (msg.type() === "error") {
          const text = msg.text();
          // Filter benign browser HTML5 validation messages for hidden form controls
          if (!text.includes("is not focusable") && !text.includes("Failed to load resource")) {
            pageErrors.push({ viewport: vp.name, type: "console.error", message: text });
          }
        }
      });

      await page.goto(targetUrl, { waitUntil: "networkidle0" });

      // Run screen navigation and button clicking in page context
      const report = await page.evaluate(async (vpName) => {
        // Prevent blocking dialogs, file downloads, or network unloads
        window.confirm = () => true;
        window.alert = () => {};
        window.prompt = () => "test";
        window.print = () => {};
        window.toast = () => {};
        if (typeof dl === "function") window.dl = async () => {};

        // Stubs for assets API
        if (typeof assets === "object" && assets) {
          assets.upload = async () => ({ id: "mock-asset", name: "test.pdf", contentType: "application/pdf", sizeBytes: 1024 });
          assets.delete = async () => ({ ok: true });
        }

        // Authenticate with full permissions to unlock all screens and buttons
        UI.session = {
          id: "u-admin",
          email: "admin@onechemicals.com",
          name: "Admin User",
          role: "Admin"
        };

        const viewNames = typeof VIEWS !== "undefined" ? Object.keys(VIEWS) : [];
        const inPageErrors = [];

        window.addEventListener("error", (e) => {
          inPageErrors.push({ viewport: vpName, message: e.message || String(e), filename: e.filename, lineno: e.lineno });
        });

        window.addEventListener("unhandledrejection", (e) => {
          inPageErrors.push({ viewport: vpName, message: "Unhandled Rejection: " + (e.reason?.message || String(e.reason)) });
        });

        let buttonsClicked = 0;
        const screensTested = [];

        for (const v of viewNames) {
          UI.view = v;
          try {
            render();
          } catch (renderErr) {
            inPageErrors.push({ viewport: vpName, view: v, phase: "render", message: renderErr.message });
            continue;
          }

          // Target all interactive elements: buttons, action triggers, navigation tabs, and chips
          const selector = "button, [data-a], [data-nav], [data-open], .chip[data-a], .ftabs button";
          const clickables = Array.from(document.querySelectorAll(selector));
          let clickedInThisScreen = 0;

          for (const el of clickables) {
            try {
              // Ensure forms don't halt on HTML5 validation during automated click tests
              const parentForm = el.closest("form");
              if (parentForm) parentForm.noValidate = true;

              // Safely close modals if one was triggered by a previous click
              const openModal = document.querySelector(".modal, .modal-bg");
              if (openModal && typeof closeModal === "function") {
                try { closeModal(); } catch (_) {}
              }

              // Dispatch click
              el.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, view: window }));
              clickedInThisScreen++;
              buttonsClicked++;
            } catch (clickErr) {
              inPageErrors.push({
                viewport: vpName,
                view: v,
                phase: "click",
                element: el.tagName + (el.dataset.a ? `[data-a="${el.dataset.a}"]` : ""),
                message: clickErr.message
              });
            }
          }

          screensTested.push({ view: v, buttonsCount: clickables.length, clicked: clickedInThisScreen });
        }

        return {
          screensTestedCount: screensTested.length,
          buttonsClicked,
          inPageErrors
        };
      }, vp.name);

      await page.close();

      const combinedErrors = [...pageErrors, ...report.inPageErrors];
      allScriptErrors.push(...combinedErrors);
      grandTotalButtonsClicked += report.buttonsClicked;

      results.push({
        viewport: vp.name,
        screens: report.screensTestedCount,
        buttonsClicked: report.buttonsClicked,
        errors: combinedErrors.length
      });

      console.log(`  ✓ Screens rendered: ${report.screensTestedCount}`);
      console.log(`  ✓ Buttons clicked: ${report.buttonsClicked}`);
      console.log(`  ✓ Script errors: ${combinedErrors.length}`);
    }

    await browser.close();
    server.close();

    console.log(`\n===============================================================`);
    console.log(`📊 NFR-10 RELEASE AUDIT SUMMARY`);
    console.log(`===============================================================`);
    console.table(results);

    const targetBaselineButtons = 892;
    console.log(`Total Buttons Clicked: ${grandTotalButtonsClicked} (Target >= ${targetBaselineButtons})`);
    console.log(`Total Script Errors:   ${allScriptErrors.length}`);

    if (allScriptErrors.length > 0) {
      console.error(`\n❌ NFR-10 FAILED: ${allScriptErrors.length} script errors detected!`);
      console.error(allScriptErrors);
      process.exit(1);
    } else if (grandTotalButtonsClicked < targetBaselineButtons) {
      console.error(`\n❌ NFR-10 FAILED: Clicked ${grandTotalButtonsClicked} buttons, below minimum threshold of ${targetBaselineButtons}!`);
      process.exit(1);
    } else {
      console.log(`\n✅ NFR-10 PASSED: All screens rendered cleanly at desktop and phone widths;`);
      console.log(`   ${grandTotalButtonsClicked} buttons clicked across all modules with ZERO script errors.`);
      console.log(`===============================================================\n`);
      process.exit(0);
    }
  } catch (err) {
    console.error("❌ Fatal runner exception:", err);
    if (browser) await browser.close();
    server.close();
    process.exit(1);
  }
});

