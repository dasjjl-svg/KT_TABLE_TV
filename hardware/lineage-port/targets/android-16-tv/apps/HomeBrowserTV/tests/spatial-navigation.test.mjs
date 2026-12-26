// Run with CHROME_BIN=/path/to/chromium node --test tests/spatial-navigation.test.mjs
import { test } from 'node:test'
import { strict as assert } from 'node:assert'
import { execFileSync } from 'node:child_process'
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'

test('selects visible items, activates only on OK, scrolls lists and exits to the toolbar', () => {
    const script = readFileSync(new URL('../assets/spatial-navigation.js', import.meta.url), 'utf8')
    const dir = mkdtempSync(join(tmpdir(), 'browser-tv-'))
    const path = join(dir, 'navigation.html')
    try {
        writeFileSync(path, `<!DOCTYPE html>
            <style>
                body { margin: 0 }
                a, button, input { box-sizing: border-box; width: 110px; height: 45px; margin: 8px; display: block }
                .row { display: flex }
                #list { height: 120px; overflow-y: auto; width: 180px }
            </style>
            <div class="row">
                <input id="query" style="outline: 1px solid red">
                <button disabled>Disabled</button><button id="search">Search</button>
            </div>
            <div class="row">
                <a id="first" href="#a"><b>First</b></a>
                <a hidden href="#hidden" style="display:none">Hidden</a>
                <a aria-disabled="true" href="#disabled">Disabled</a>
                <a id="second" href="#b">Second</a>
            </div>
            <div id="list"><button id="one">One</button><button id="two">Two</button>
                <button id="three">Three</button><button id="four">Four</button></div>
            <script>
                const navigate = ${script}
                const results = []
                try {
                    const current = () => window.__ct1105Selection?.element?.id
                    const move = (key, id) => {
                        navigate(key)
                        if (current() !== id) throw Error(key + ' selected ' + current() + ' instead of ' + id)
                    }
                    move('enter', 'query')
                    if (document.activeElement.id === 'query') throw Error('focusing a field opened the keyboard')
                    move('right', 'search')
                    if (query.style.outline !== 'red solid 1px') throw Error('outline was not restored')
                    move('down', 'second')
                    move('left', 'first')
                    query.focus()
                    move('down', 'first')
                    if (document.activeElement === query) throw Error('autofocused field trapped the D-pad')
                    const [x, y] = navigate('activate')
                    if (document.elementFromPoint(x * innerWidth, y * innerHeight).closest('a').id !== 'first')
                        throw Error('incorrect activation target')
                    move('down', 'one')
                    move('down', 'two')
                    move('down', 'three')
                    if (!list.scrollTop) throw Error('nested list did not scroll')
                    move('clear', undefined)
                    move('enter', 'query')
                    if (navigate('up') !== 'toolbar' || current()) throw Error('failed to exit to toolbar')
                    move('down', 'query')
                    query.remove()
                    if (navigate('activate')) throw Error('stale selection caused a tap')
                    move('enter', 'search')
                    move('clear', undefined)
                    const field = document.createElement('input')
                    field.type = 'search'
                    field.id = 'query2'
                    document.body.append(field)
                    move('enter', 'query2')
                    const cover = document.createElement('div')
                    cover.style = 'position:fixed;inset:0;background:white'
                    cover.innerHTML = '<button id="modal">Close</button>'
                    document.body.append(cover)
                    move('down', 'modal')
                    document.body.dataset.status = 'passed'
                } catch (error) { document.body.dataset.failure = error.message }
            </script>`)
        const html = execFileSync(process.env.CHROME_BIN || 'chromium', [
            '--headless', '--disable-gpu', '--no-first-run', '--disable-background-networking',
            '--user-data-dir=' + join(dir, 'profile'), '--window-size=1024,640', '--dump-dom', pathToFileURL(path).href,
        ], { encoding: 'utf8', timeout: 15000, stdio: ['ignore', 'pipe', 'pipe'] })
        assert.match(html, /<body data-status="passed"/, html.match(/<body[^>]*>/)?.[0])
    } finally {
        rmSync(dir, { recursive: true, force: true })
    }
})
