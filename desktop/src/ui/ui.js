const at = (id) => document.getElementById(id);
let began = 0;
let detail = '';

function button(name, label, main) {
    const made = document.createElement('button');
    made.textContent = label;
    made.id = name;
    if (main) made.className = 'main';
    made.addEventListener('click', () => window.app.ask(name));
    return made;
}

function clock() {
    if (!began) return;
    const seconds = Math.floor((Date.now() - began) / 1000);
    const time = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
    at('detail').textContent = detail ? `${detail}  ·  ${time}` : time;
}

/** Everything on the screen comes from the state the app sends: there is none here. */
function draw(state) {
    document.documentElement.lang = state.language;
    at('title').textContent = state.title;
    at('text').textContent = state.text || '';
    at('problem').hidden = !state.problem;
    at('problem').textContent = state.problem || '';
    at('where').hidden = !state.folder;
    at('folder').textContent = state.folder || '';
    at('where-label').textContent = state.whereLabel || '';
    at('change').hidden = !state.changeLabel;
    at('change').textContent = state.changeLabel || '';
    at('choices').hidden = !state.choices;
    at('choices').replaceChildren(...(state.choices || []).map(([name, label, note]) => {
        const made = button(name, label);
        const small = document.createElement('small');
        small.textContent = note;
        made.append(small);
        return made;
    }));
    at('steps').hidden = !state.steps;
    const now = (state.steps || []).findIndex((step) => step.now);
    at('steps').replaceChildren(...(state.steps || []).map((step, i) => {
        const item = document.createElement('li');
        item.textContent = step.label;
        item.className = i < now ? 'done' : i === now ? 'now' : '';
        if (i === now) item.setAttribute('aria-current', 'step');
        return item;
    }));
    at('progress').hidden = typeof state.progress !== 'number';
    at('progress').value = state.progress || 0;
    began = state.began || 0;
    detail = state.detail || '';
    at('detail').textContent = '';
    clock();
    at('star').hidden = !state.star;
    at('star').textContent = state.star || '';
    // a button being pressed must not be replaced under the finger
    const wanted = JSON.stringify(state.actions || []);
    if (at('actions').dataset.wanted !== wanted) {
        at('actions').dataset.wanted = wanted;
        at('actions').replaceChildren(...(state.actions || []).map(([name, label], i) => button(name, label, i === 0 && !state.choices)));
    }
}

at('change').addEventListener('click', () => window.app.ask('choose'));
at('star').addEventListener('click', () => window.app.ask('star'));
setInterval(clock, 1000);
window.app.onState(draw);
window.app.ask('state').then(draw);
