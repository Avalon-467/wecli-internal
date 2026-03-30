const { test, expect } = require('@playwright/test');

async function stubStudioNetwork(page, calls) {
  const json = (route, payload, status = 200) =>
    route.fulfill({
      status,
      contentType: 'application/json',
      body: JSON.stringify(payload),
    });

  await page.route(/https:\/\/cdn\.tailwindcss\.com\/?.*/, (route) =>
    route.fulfill({
      contentType: 'application/javascript',
      body: 'window.tailwind = window.tailwind || {};',
    })
  );
  await page.route(/https:\/\/cdnjs\.cloudflare\.com\/.*marked.*\.js/, (route) =>
    route.fulfill({
      contentType: 'application/javascript',
      body: `
        window.marked = {
          __teamclawConfigured: false,
          parse: (value) => value,
          setOptions() {},
        };
      `,
    })
  );
  await page.route(/https:\/\/cdnjs\.cloudflare\.com\/.*highlight.*\.js/, (route) =>
    route.fulfill({
      contentType: 'application/javascript',
      body: `
        window.hljs = {
          getLanguage() { return true; },
          highlight(code) { return { value: code }; },
          highlightElement() {},
        };
      `,
    })
  );
  await page.route(/https:\/\/cdnjs\.cloudflare\.com\/.*highlight.*\.css/, (route) =>
    route.fulfill({
      contentType: 'text/css',
      body: '',
    })
  );

  await page.route('**/proxy_check_session', (route) => json(route, { valid: true, user_id: 'smoke-user' }));
  await page.route('**/proxy_tools', (route) => json(route, []));
  await page.route('**/proxy_oasis/topics', (route) => json(route, []));
  await page.route('**/proxy_sessions', (route) => json(route, { sessions: [] }));
  await page.route('**/proxy_sessions_status', (route) => json(route, { sessions: [] }));
  await page.route('**/proxy_session_history', (route) => json(route, { messages: [] }));
  await page.route('**/proxy_tunnel/status', (route) => json(route, { running: false, public_domain: '' }));
  await page.route('**/teams', (route) => json(route, { teams: ['Smoke Team'] }));
  await page.route('**/proxy_visual/experts*', (route) => json(route, []));
  await page.route('**/proxy_openclaw_sessions', (route) => json(route, { available: true, agents: [] }));
  await page.route('**/api/setup_status', (route) =>
    json(route, {
      llm_configured: true,
      openclaw_installed: true,
      antigravity_running: false,
      password_set: true,
      current_provider: 'openai',
      current_model: 'gpt-5.4',
      current_base_url: 'https://api.openai.com',
    })
  );
  await page.route('**/proxy_settings_full', async (route) => {
    if (route.request().method() !== 'GET') {
      return json(route, { status: 'success', updated: [] });
    }
    return json(route, {
      settings: {
        LLM_PROVIDER: 'openai',
        LLM_API_KEY: '****saved-key',
        LLM_BASE_URL: 'https://api.openai.com',
        LLM_MODEL: 'gpt-5.4',
        TINYFISH_API_KEY: '****tinyfish',
        TINYFISH_BASE_URL: 'https://agent.tinyfish.ai',
        TINYFISH_MONITOR_DB_PATH: '/tmp/tinyfish_monitor.db',
        TINYFISH_MONITOR_TARGETS_PATH: '/tmp/tinyfish_targets.json',
        TINYFISH_MONITOR_ENABLED: 'false',
        TINYFISH_MONITOR_CRON: '',
      },
    });
  });
  await page.route('**/api/tinyfish/status*', (route) =>
    json(route, {
      ok: true,
      config: {
        api_key_configured: true,
        targets_path_exists: true,
        base_url: 'https://agent.tinyfish.ai',
        targets_path: '/tmp/tinyfish_targets.json',
        db_path: '/tmp/tinyfish_monitor.db',
        cron: '',
        enabled: false,
      },
      pending_runs: 0,
      recent_runs: [],
      sites: [],
      recent_changes: [],
    })
  );
  await page.route('**/api/import_openclaw_config', (route) => {
    calls.importOpenClaw += 1;
    return json(route, {
      provider: 'openai',
      api_key: 'sk-imported',
      base_url: 'https://api.openai.com',
      model: 'gpt-5.4',
    });
  });
  await page.route('**/api/discover_models', (route) => json(route, { models: ['gpt-5.4', 'gpt-4o'] }));
  await page.route('**/api/export_openclaw_config', async (route) => {
    calls.exportOpenClaw += 1;
    const payload = await route.request().postDataJSON();
    calls.lastExportPayload = payload;
    return json(route, {
      ok: true,
      model_ref: 'openai/gpt-5.4',
      restarted: true,
    });
  });
  await page.route('**/api/tinyfish/run', async (route) => {
    calls.tinyfishRun += 1;
    return json(route, {
      ok: true,
      run_ids: ['run-smoke-1'],
    });
  });
}

test('studio workflow tab and settings actions stay responsive', async ({ page }) => {
  const calls = {
    importOpenClaw: 0,
    exportOpenClaw: 0,
    tinyfishRun: 0,
    lastExportPayload: null,
  };
  const pageErrors = [];

  page.on('pageerror', (error) => pageErrors.push(error.message));
  page.on('dialog', async (dialog) => {
    pageErrors.push(`unexpected dialog: ${dialog.message()}`);
    await dialog.dismiss();
  });

  await stubStudioNetwork(page, calls);
  await page.addInitScript(() => {
    window.alert = () => {};
    window.confirm = () => true;
  });

  await page.goto('/studio');

  await expect(page.locator('#chat-screen')).toBeVisible();
  await expect(page.locator('#tab-chat')).toHaveClass(/active/);

  await page.locator('#tab-orchestrate').click();
  await expect(page.locator('#tab-orchestrate')).toHaveClass(/active/);
  await expect(page.locator('#page-orchestrate')).toHaveClass(/active/);
  await expect.poll(async () => {
    return page.locator('#page-loading-overlay').evaluate((el) => el.classList.contains('loading-visible'));
  }).toBe(false);

  await page.locator('.hamburger-btn').click();
  await page.locator('#hamburger-panel button[onclick*="openSettings(); closeHamburgerMenu();"]').click();

  await expect(page.locator('#settings-modal')).toBeVisible();
  await expect(page.locator('#settings-export-openclaw-btn')).toBeEnabled();
  await expect(page.locator('#tinyfish-run-btn')).toBeVisible();

  await page.locator('#settings-import-openclaw-btn').click();
  await expect.poll(() => calls.importOpenClaw).toBe(1);

  await page.locator('#settings-export-openclaw-btn').click();
  await expect.poll(() => calls.exportOpenClaw).toBe(1);
  expect(calls.lastExportPayload).toMatchObject({
    provider: 'openai',
    base_url: 'https://api.openai.com',
    model: 'gpt-5.4',
  });

  await page.locator('#tinyfish-run-btn').click();
  await expect.poll(() => calls.tinyfishRun).toBe(1);

  expect(pageErrors).toEqual([]);
});
