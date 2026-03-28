(function () {
    function _parseSseBlock(block) {
        const lines = block.split('\n');
        const dataLines = [];
        let eventName = '';
        for (const rawLine of lines) {
            const line = rawLine.replace(/\r$/, '');
            if (!line || line.startsWith(':')) continue;
            const idx = line.indexOf(':');
            const field = idx >= 0 ? line.slice(0, idx) : line;
            const value = idx >= 0 ? line.slice(idx + 1).replace(/^ /, '') : '';
            if (field === 'event') {
                eventName = value;
            } else if (field === 'data') {
                dataLines.push(value);
            }
        }
        const payload = dataLines.join('\n').trim();
        if (!payload) return null;
        try {
            const parsed = JSON.parse(payload);
            if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
                if (eventName && !parsed.type) parsed.type = eventName;
                return parsed;
            }
            return { type: eventName || 'DATA', data: parsed };
        } catch (err) {
            return { type: eventName || 'MALFORMED', raw: payload, error: String(err && err.message || err) };
        }
    }

    async function consumeJsonSseStream(response, onEvent) {
        if (!response || !response.body || !response.body.getReader) {
            throw new Error('Streaming is not supported in this browser.');
        }
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';

        while (true) {
            const { done, value } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n');
            const blocks = buffer.split('\n\n');
            buffer = blocks.pop() || '';
            for (const block of blocks) {
                const event = _parseSseBlock(block);
                if (event) {
                    await onEvent(event);
                }
            }
        }

        buffer += decoder.decode();
        const finalBlock = buffer.replace(/\r\n/g, '\n').trim();
        if (finalBlock) {
            const event = _parseSseBlock(finalBlock);
            if (event) {
                await onEvent(event);
            }
        }
    }

    function countTinyfishItems(result) {
        if (!result || typeof result !== 'object') return 0;
        for (const key of ['items', 'prices', 'plans', 'products', 'results', 'data']) {
            const value = result[key];
            if (Array.isArray(value)) return value.length;
        }
        return 0;
    }

    window.TeamClawTinyFish = {
        consumeJsonSseStream,
        countTinyfishItems,
    };
})();
