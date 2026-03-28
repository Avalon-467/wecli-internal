(function () {
    const state = {
        controller: null,
        selectedSite: '',
    };

    function $(id) {
        return document.getElementById(id);
    }

    function escapeHtml(value) {
        const div = document.createElement('div');
        div.textContent = value == null ? '' : String(value);
        return div.innerHTML;
    }

    function setPageStatus(text, tone) {
        const el = $('creator-page-status');
        if (!el) return;
        const colors = {
            muted: 'rgba(226, 232, 240, 0.84)',
            success: '#86efac',
            warning: '#fcd34d',
            error: '#fca5a5',
            running: '#93c5fd',
        };
        el.textContent = text;
        el.style.color = colors[tone] || colors.muted;
    }

    function setConfigPill(text, tone) {
        const el = $('creator-config-pill');
        if (!el) return;
        const presets = {
            muted: ['rgba(37, 99, 235, 0.10)', '#1d4ed8'],
            success: ['rgba(16, 185, 129, 0.14)', '#047857'],
            warning: ['rgba(245, 158, 11, 0.16)', '#b45309'],
            error: ['rgba(239, 68, 68, 0.16)', '#b91c1c'],
            running: ['rgba(59, 130, 246, 0.16)', '#1d4ed8'],
        };
        const preset = presets[tone] || presets.muted;
        el.textContent = text;
        el.style.background = preset[0];
        el.style.color = preset[1];
    }

    function setLiveStatus(text, tone) {
        const el = $('creator-live-status');
        if (!el) return;
        const colors = {
            muted: '#516176',
            success: '#047857',
            warning: '#b45309',
            error: '#b91c1c',
            running: '#2563eb',
        };
        el.textContent = text;
        el.style.color = colors[tone] || colors.muted;
    }

    function setLiveButtons(running) {
        const selectEl = $('creator-target-select');
        const startBtn = $('creator-start-btn');
        const stopBtn = $('creator-stop-btn');
        if (selectEl) selectEl.disabled = running;
        if (startBtn) startBtn.disabled = running;
        if (stopBtn) stopBtn.disabled = !running;
    }

    function setWatchLink(url) {
        const el = $('creator-live-watch');
        if (!el) return;
        if (!url) {
            el.innerHTML = '';
            return;
        }
        el.innerHTML = '<a href="' + escapeHtml(url) + '" target="_blank" rel="noopener noreferrer">Open TinyFish Live Watch</a>';
    }

    function setPreviewUrl(url) {
        const iframe = $('creator-live-preview');
        const placeholder = $('creator-live-preview-placeholder');
        if (!iframe || !placeholder) return;
        if (!url) {
            iframe.removeAttribute('src');
            placeholder.style.display = 'flex';
            placeholder.textContent = '等待 TinyFish 返回 streaming_url...';
            return;
        }
        iframe.src = url;
        placeholder.style.display = 'none';
    }

    function clearLiveLog() {
        const el = $('creator-live-log');
        if (!el) return;
        el.textContent = '还没有实时事件';
        el.dataset.empty = '1';
    }

    function appendLiveLog(title, detail, tone) {
        const el = $('creator-live-log');
        if (!el) return;
        const colors = {
            normal: '#dbeafe',
            success: '#86efac',
            warning: '#fcd34d',
            error: '#fca5a5',
            info: '#93c5fd',
        };
        if (el.dataset.empty !== '0') {
            el.textContent = '';
            el.dataset.empty = '0';
        }
        const row = document.createElement('div');
        row.style.padding = '8px 0';
        row.style.borderBottom = '1px solid rgba(148, 163, 184, 0.16)';
        const titleEl = document.createElement('div');
        titleEl.style.fontWeight = '700';
        titleEl.style.color = colors[tone] || colors.normal;
        titleEl.textContent = title;
        row.appendChild(titleEl);
        if (detail) {
            const detailEl = document.createElement('div');
            detailEl.style.marginTop = '4px';
            detailEl.style.color = 'rgba(219, 234, 254, 0.82)';
            detailEl.textContent = detail;
            row.appendChild(detailEl);
        }
        el.appendChild(row);
        el.scrollTop = el.scrollHeight;
    }

    function renderResult(event) {
        const el = $('creator-live-result');
        if (!el) return;
        const summary = event.teamclaw_summary || {};
        const itemCount = window.TeamClawTinyFish ? window.TeamClawTinyFish.countTinyfishItems(event.result) : 0;
        const snapshots = summary.snapshot_count != null ? summary.snapshot_count : itemCount;
        const changes = summary.change_count != null ? summary.change_count : '-';
        el.innerHTML =
            '<div class="creator-result-card">' +
                '<h3>本次实时任务结果</h3>' +
                '<div class="creator-result-grid">' +
                    '<div><strong>Status</strong><br>' + escapeHtml(event.status || event.type || '-') + '</div>' +
                    '<div><strong>Run ID</strong><br>' + escapeHtml(event.run_id || summary.run_id || '-') + '</div>' +
                    '<div><strong>Snapshots</strong><br>' + escapeHtml(String(snapshots)) + '</div>' +
                    '<div><strong>Changes</strong><br>' + escapeHtml(String(changes)) + '</div>' +
                '</div>' +
            '</div>';
    }

    function eventDetail(event) {
        const candidates = [
            event.message,
            event.detail,
            event.progress,
            event.status_message,
            event.step,
            event.url,
        ];
        for (const value of candidates) {
            if (value) return String(value);
        }
        if (event.result && window.TeamClawTinyFish) {
            const count = window.TeamClawTinyFish.countTinyfishItems(event.result);
            if (count) return count + ' items extracted';
        }
        if (event.error) {
            if (typeof event.error === 'string') return event.error;
            try {
                return JSON.stringify(event.error);
            } catch (err) {
                return String(event.error);
            }
        }
        try {
            return JSON.stringify(event);
        } catch (err) {
            return String(event);
        }
    }

    function handleLiveEvent(event) {
        const type = String(event.type || '').toUpperCase();
        if (type === 'HEARTBEAT') {
            setLiveStatus('TinyFish 正在实时爬取中', 'running');
            return { terminal: false };
        }
        if (type === 'STARTED') {
            setLiveStatus('TinyFish 已启动实时任务', 'running');
            appendLiveLog('STARTED', eventDetail(event), 'info');
            return { terminal: false };
        }
        if (type === 'STREAMING_URL') {
            const url = event.streaming_url || event.url || '';
            setWatchLink(url);
            setPreviewUrl(url);
            appendLiveLog('STREAMING_URL', url, 'info');
            return { terminal: false };
        }
        if (type === 'PROGRESS') {
            setLiveStatus('TinyFish 正在实时爬取中', 'running');
            appendLiveLog('PROGRESS', eventDetail(event), 'normal');
            return { terminal: false };
        }
        if (type === 'COMPLETE') {
            const status = String(event.status || 'COMPLETED').toUpperCase();
            const tone = status === 'COMPLETED' ? 'success' : (status === 'FAILED' ? 'error' : 'warning');
            setLiveStatus('TinyFish 实时任务结束 · ' + status, tone);
            appendLiveLog('COMPLETE', eventDetail(event), tone);
            renderResult(event);
            return { terminal: true };
        }
        if (type === 'ERROR') {
            setLiveStatus('TinyFish 实时任务失败', 'error');
            appendLiveLog('ERROR', eventDetail(event), 'error');
            return { terminal: true };
        }
        appendLiveLog(type || 'EVENT', eventDetail(event), 'normal');
        return { terminal: false };
    }

    function renderTargets(targets) {
        const selectEl = $('creator-target-select');
        if (!selectEl) return;
        const list = Array.isArray(targets) ? targets : [];
        const urlSelected = new URLSearchParams(window.location.search).get('site') || '';
        const selected = state.selectedSite || urlSelected || (selectEl.value || '');
        if (!list.length) {
            selectEl.innerHTML = '<option value="">暂无可用目标</option>';
            selectEl.disabled = true;
            return;
        }
        selectEl.disabled = !!state.controller;
        selectEl.innerHTML = list.map((target) => {
            const label = (target.site_name || target.site_key) + ' · ' + (target.url || '');
            return '<option value="' + escapeHtml(target.site_key || '') + '">' + escapeHtml(label) + '</option>';
        }).join('');
        if (selected && list.some((target) => target.site_key === selected)) {
            selectEl.value = selected;
        }
        state.selectedSite = selectEl.value;
    }

    function renderConfig(data) {
        const cfg = data.config || {};
        const configured = cfg.api_key_configured && cfg.targets_path_exists;
        setConfigPill(configured ? 'TinyFish Ready' : 'Need Config', configured ? 'success' : 'warning');
        setPageStatus(
            configured
                ? ('已加载 ' + ((data.targets || []).length || 0) + ' 个目标，pending ' + (data.pending_runs || 0))
                : 'TinyFish 还没配置完整，先检查 API Key 和 targets 文件',
            configured ? 'success' : 'warning'
        );
        const configEl = $('creator-config');
        if (!configEl) return;
        configEl.innerHTML =
            '<div class="creator-item"><div class="creator-item-title">Base URL</div><div class="creator-item-subtitle">' + escapeHtml(cfg.base_url || '-') + '</div></div>' +
            '<div class="creator-item"><div class="creator-item-title">Targets</div><div class="creator-item-subtitle">' + escapeHtml(cfg.targets_path || '-') + ' ' + (cfg.targets_path_exists ? '✅' : '⚠️') + '</div></div>' +
            '<div class="creator-item"><div class="creator-item-title">DB</div><div class="creator-item-subtitle">' + escapeHtml(cfg.db_path || '-') + '</div></div>' +
            '<div class="creator-item"><div class="creator-item-title">Cron</div><div class="creator-item-subtitle">' + escapeHtml(cfg.cron || '-') + '</div></div>' +
            (data.targets_error
                ? '<div class="creator-item"><div class="creator-item-title">Targets Error</div><div class="creator-item-subtitle">' + escapeHtml(data.targets_error) + '</div></div>'
                : '');
    }

    function renderRecentRuns(runs) {
        const el = $('creator-runs');
        if (!el) return;
        const list = Array.isArray(runs) ? runs.slice(0, 6) : [];
        if (!list.length) {
            el.innerHTML = '<div class="creator-item"><div class="creator-item-subtitle">暂无运行记录</div></div>';
            return;
        }
        el.innerHTML = list.map((run) =>
            '<div class="creator-item">' +
                '<div class="creator-item-title">' + escapeHtml(run.site_name || run.site_key || run.run_id) + '</div>' +
                '<div class="creator-item-subtitle">' + escapeHtml(run.status || '-') + ' · ' + escapeHtml(run.finished_at || run.started_at || run.submitted_at || '-') + '</div>' +
            '</div>'
        ).join('');
    }

    function renderSites(sites) {
        const el = $('creator-sites');
        if (!el) return;
        const list = Array.isArray(sites) ? sites.slice(0, 4) : [];
        if (!list.length) {
            el.innerHTML = '<div class="creator-item"><div class="creator-item-subtitle">暂无站点快照</div></div>';
            return;
        }
        el.innerHTML = list.map((site) => {
            const items = (site.snapshots || []).slice(0, 3).map((snap) =>
                '<div class="creator-item-subtitle"><strong>' + escapeHtml(snap.item_name || snap.plan_name || snap.item_key) + '</strong> · ' + escapeHtml(snap.amount_text || '-') + '</div>'
            ).join('');
            return (
                '<div class="creator-item">' +
                    '<div class="creator-item-title">' + escapeHtml(site.site_name || site.site_key) + '</div>' +
                    '<div class="creator-item-subtitle">' + escapeHtml(site.captured_at || '-') + ' · ' + escapeHtml(String(site.snapshot_count || 0)) + ' items</div>' +
                    items +
                '</div>'
            );
        }).join('');
    }

    async function refreshOverview(sync) {
        setPageStatus('正在读取 TinyFish 概览...', 'running');
        const resp = await fetch('/api/tinyfish/status' + (sync ? '?sync=1' : ''));
        const data = await resp.json();
        if (!resp.ok || data.ok === false) {
            throw new Error(data.error || 'Failed to load TinyFish status');
        }
        renderTargets(data.targets || []);
        renderConfig(data);
        renderRecentRuns(data.recent_runs || []);
        renderSites(data.sites || []);
        return data;
    }

    async function startLiveRun() {
        const selectEl = $('creator-target-select');
        const siteKey = selectEl ? String(selectEl.value || '').trim() : '';
        if (!siteKey) {
            setLiveStatus('请先选择一个目标站点', 'warning');
            return;
        }
        if (!window.TeamClawTinyFish || !window.TeamClawTinyFish.consumeJsonSseStream) {
            setLiveStatus('TinyFish live helper 未加载', 'error');
            return;
        }

        stopLiveRun(false);
        state.controller = new AbortController();
        state.selectedSite = siteKey;
        setLiveButtons(true);
        setLiveStatus('正在连接 TinyFish SSE · ' + siteKey, 'running');
        setWatchLink('');
        setPreviewUrl('');
        clearLiveLog();
        $('creator-live-result').innerHTML = '';

        let sawTerminal = false;
        try {
            const resp = await fetch('/api/tinyfish/live-run', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ site_key: siteKey }),
                signal: state.controller.signal,
            });
            if (!resp.ok) {
                const data = await resp.json().catch(() => ({}));
                throw new Error(data.error || ('HTTP ' + resp.status));
            }
            await window.TeamClawTinyFish.consumeJsonSseStream(resp, async (event) => {
                const outcome = handleLiveEvent(event || {});
                if (outcome && outcome.terminal) {
                    sawTerminal = true;
                }
            });
            if (!sawTerminal) {
                setLiveStatus('实时流已结束', 'warning');
            }
        } catch (err) {
            if (err.name === 'AbortError') {
                setLiveStatus('已停止本地实时查看', 'warning');
                appendLiveLog('STOPPED', '已停止本地实时查看', 'warning');
            } else {
                setLiveStatus(err.message || 'TinyFish live run failed', 'error');
                appendLiveLog('ERROR', err.message || String(err), 'error');
            }
        } finally {
            state.controller = null;
            setLiveButtons(false);
            await refreshOverview(false).catch(() => {});
        }
    }

    function stopLiveRun(notify) {
        if (!state.controller) {
            if (notify) {
                setLiveStatus('选择一个目标后即可开始实时查看 TinyFish 爬取过程', 'muted');
            }
            setLiveButtons(false);
            return;
        }
        state.controller.abort();
    }

    async function init() {
        $('creator-start-btn').addEventListener('click', startLiveRun);
        $('creator-stop-btn').addEventListener('click', function () { stopLiveRun(true); });
        $('creator-refresh-btn').addEventListener('click', function () {
            refreshOverview(true).catch((err) => {
                setPageStatus(err.message || '加载失败', 'error');
            });
        });
        $('creator-target-select').addEventListener('change', function (event) {
            state.selectedSite = event.target.value || '';
        });

        setLiveButtons(false);
        clearLiveLog();
        try {
            await refreshOverview(true);
        } catch (err) {
            setConfigPill('Load Failed', 'error');
            setPageStatus(err.message || 'TinyFish 概览加载失败', 'error');
        }
    }

    window.addEventListener('beforeunload', function () {
        stopLiveRun(false);
    });
    window.addEventListener('DOMContentLoaded', init);
})();
