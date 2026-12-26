// Evaluated in the current WebView document. Keep the selection separate from
// DOM focus so moving over the search field doesn't summon the keyboard.
(function navigate(command) {
    const previous = window.__ct1105Selection;
    function clear() {
        if (!previous) return;
        for (const [name, value, priority] of previous.styles) {
            previous.element.style.setProperty(name, value, priority);
        }
        delete window.__ct1105Selection;
    }
    if (command === 'clear') return clear();

    const selector = [
        'a[href]', 'button', 'input:not([type=hidden])', 'textarea', 'select', 'summary',
        'video[controls]', '[contenteditable=true]', '[tabindex]:not([tabindex="-1"])',
        '[role=button]', '[role=link]', '[role=checkbox]', '[role=radio]', '[role=tab]',
        '[role=switch]', '[role=menuitem]', '[role=option]', '[onclick]'
    ].join(',');
    const viewport = window.visualViewport;
    const x0 = viewport ? viewport.offsetLeft : 0;
    const y0 = viewport ? viewport.offsetTop : 0;
    const width = viewport ? viewport.width : innerWidth;
    const height = viewport ? viewport.height : innerHeight;

    // Use the visible part of the link, including wrapped search result titles.
    function box(element) {
        if (!element || !element.isConnected) return null;
        const r = element.getBoundingClientRect();
        const left = Math.max(x0, r.left), right = Math.min(x0 + width, r.right);
        const top = Math.max(y0, r.top), bottom = Math.min(y0 + height, r.bottom);
        if (right - left < 4 || bottom - top < 4) return null;
        // Most links on long search pages are offscreen. Skip style and hit
        // testing for them before walking any ancestor chains.
        if (element.matches(':disabled') ||
            element.closest('[hidden],[inert],[aria-hidden=true],[aria-disabled=true]')) return null;
        const style = getComputedStyle(element);
        if (style.visibility !== 'visible' || style.opacity === '0') return null;
        const x = (left + right) / 2, y = (top + bottom) / 2;
        // Exclude controls covered by modal dialogs, sticky headers or clipped parents.
        const hit = document.elementFromPoint(x, y);
        if (!hit || hit.closest(selector) !== element) return null;
        return {element, left, right, top, bottom, x, y};
    }

    function select(target) {
        if (previous && previous.element === target.element) return;
        clear();
        const element = target.element;
        const styles = ['outline', 'outline-offset'].map(name =>
            [name, element.style.getPropertyValue(name), element.style.getPropertyPriority(name)]);
        window.__ct1105Selection = {element, styles};
        element.style.setProperty('outline', '3px solid #008cea', 'important');
        element.style.setProperty('outline-offset', '-2px', 'important');
    }

    const up = command === 'up', down = command === 'down';
    const vertical = up || down;
    const sign = up || command === 'left' ? -1 : 1;
    function bestCandidate(from) {
        let best, bestScore = Infinity;
        for (const element of document.querySelectorAll(selector)) {
            if (from && element === from.element) continue;
            const b = box(element);
            if (!b) continue;
            let score = b.top * width + b.left;
            if (!from && element.matches('[type=search],[role=searchbox],input[name=q],textarea[name=q]')) {
                score -= width * height;
            }
            if (from) {
                const forward = sign * (vertical ? b.y - from.y : b.x - from.x);
                if (forward < 2) continue;
                // Prefer the same row / column. A wide link and a narrow button
                // aligned to its edge should still count as being in the same lane.
                const gap = vertical ? Math.max(0, b.left - from.right, from.left - b.right)
                                     : Math.max(0, b.top - from.bottom, from.top - b.bottom);
                const offset = Math.abs(vertical ? b.x - from.x : b.y - from.y);
                score = forward + 4 * gap + 0.2 * offset;
            }
            if (score < bestScore) {
                best = b;
                bestScore = score;
            }
        }
        return best;
    }

    let current = previous && box(previous.element);
    // An autofocus search box, or one left focused after dismissing the
    // on-screen keyboard, must not trap directional movement in caret mode.
    if (vertical && document.activeElement?.matches('input,textarea,[contenteditable=true]')) {
        current = box(document.activeElement) || current;
        document.activeElement.blur();
    }
    if (current && command === 'activate') {
        // Android dispatches a real tap inside this WebView for the user's OK key.
        return [(current.x - x0) / width, (current.y - y0) / height];
    }
    if (current && command === 'enter') return;
    const next = bestCandidate(current);
    if (next) return select(next);
    if (!vertical) return;

    // Scroll a nested list first, then the main document. Re-evaluate after
    // scrolling so a single press can reveal and select the next result.
    let parent = current && current.element.parentElement;
    while (parent && parent !== document.scrollingElement) {
        if (/(auto|scroll)/.test(getComputedStyle(parent).overflowY) &&
            (up ? parent.scrollTop > 0 : parent.scrollTop + parent.clientHeight < parent.scrollHeight)) break;
        parent = parent.parentElement;
    }
    const scroller = parent || document.scrollingElement;
    if (!scroller) return;
    if (up && scroller.scrollTop <= 0) {
        clear();
        return 'toolbar';
    }
    const before = scroller.scrollTop;
    scroller.scrollBy({top: sign * scroller.clientHeight * 0.65, behavior: 'instant'});
    const delta = scroller.scrollTop - before;
    if (!delta) return;
    const origin = current && {...current, y: current.y - delta};
    const revealed = bestCandidate(origin);
    if (revealed) select(revealed);
    else clear();
})
