const byId = (id) => document.getElementById(id);
const board = byId("board");
const wheel = byId("wheel");
const labels = byId("wheel-labels");
const center = byId("wheel-center");
const proposalForm = byId("proposal-form");
const ballotForm = byId("ballot-form");
const placeInput = byId("proposal-city");
const searchButton = byId("search-place");
const placeResults = byId("place-results");
const placeMessage = byId("place-message");
const submitProposal = byId("submit-proposal");
const rankingList = byId("ranking-list");
const submitBallot = byId("submit-ballot");
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

let state = null;
let citySignature = "";
let wheelSignature = "";
let voterSignature = "";
let ranking = new Map();
let rankButtons = new Map();
let orbitLabels = [];
let revealedCount = 0;
let radius = 0;
let angle = 0;
let lastFrame = 0;
let busy = false;
let pendingPoll = false;
let mutationVersion = 0;
let searchVersion = 0;
let selectedPlace = null;

function rememberNickname(nickname) {
    try { localStorage.setItem("putashestvija-nickname", nickname); } catch { /* Optional convenience. */ }
}

try {
    const saved = localStorage.getItem("putashestvija-nickname") || "";
    byId("proposal-nickname").value = saved;
    byId("ballot-nickname").value = saved;
} catch { /* The forms also work without storage. */ }

for (const input of document.querySelectorAll("input[required]")) {
    input.addEventListener("invalid", () => {
        if (input.validity.valueMissing) input.setCustomValidity("Попунидер ово поље.");
    });
    input.addEventListener("input", () => input.setCustomValidity(""));
}

function clearPlaceSelection() {
    selectedPlace = null;
    submitProposal.disabled = true;
    placeResults.replaceChildren();
    placeResults.hidden = true;
    placeMessage.textContent = "";
}

placeInput.addEventListener("input", () => {
    searchVersion++;
    clearPlaceSelection();
    searchButton.disabled = false;
    byId("proposal-message").textContent = "";
});

function renderPlaceResults(places, query) {
    placeResults.hidden = !places.length;
    placeMessage.textContent = places.length ? "Изаберидер место." : "Нема пронађених места. Покушај са другим називом.";
    for (const place of places) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "place-option";
        button.setAttribute("aria-pressed", "false");
        const name = document.createElement("strong");
        name.textContent = place.name;
        const description = document.createElement("small");
        description.textContent = place.description;
        button.append(name, description);
        button.addEventListener("click", () => {
            selectedPlace = {query, id: place.id};
            placeInput.value = place.name;
            for (const option of placeResults.querySelectorAll(".place-option")) {
                option.setAttribute("aria-pressed", String(option === button));
            }
            placeMessage.textContent = "Место је изабрано.";
            submitProposal.disabled = busy;
        });
        placeResults.append(button);
    }
}

async function searchPlace() {
    if (busy || searchButton.disabled || !placeInput.reportValidity()) return;
    const query = placeInput.value;
    const version = ++searchVersion;
    clearPlaceSelection();
    searchButton.disabled = true;
    placeMessage.textContent = "Претражује се…";
    try {
        const response = await fetch("/api/places", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({city: query}),
        });
        const result = await response.json();
        if (version !== searchVersion) return;
        if (!response.ok) {
            placeMessage.textContent = result.error || "Претрага није успела. Покушај поново.";
            return;
        }
        renderPlaceResults(result.places, query);
    } catch {
        if (version === searchVersion) placeMessage.textContent = "Претрага није успела. Покушај поново.";
    } finally {
        if (version === searchVersion) searchButton.disabled = false;
    }
}

searchButton.addEventListener("click", searchPlace);
placeInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
        event.preventDefault();
        searchPlace();
    }
});

function layoutWheel() {
    const size = wheel.clientWidth;
    const count = orbitLabels.length;
    const width = Math.max(66, Math.min(230, size * 0.26));
    radius = Math.max(0, (size - width) / 2 - 5);
    const circumference = 2 * Math.PI * radius;
    const font = Math.max(10, Math.min(38, size * 0.044, circumference / Math.max(1, count) / 3.2));
    for (const label of orbitLabels) {
        if (!label) continue;
        label.style.width = `${width}px`;
        label.style.fontSize = `${font}px`;
    }
}

function animateWheel(now) {
    if (lastFrame && !reducedMotion.matches) {
        angle = (angle + Math.min(now - lastFrame, 100) * 2 * Math.PI / 90000) % (2 * Math.PI);
    }
    lastFrame = now;
    orbitLabels.forEach((label, index) => {
        if (!label) return;
        const position = angle + index * 2 * Math.PI / orbitLabels.length - Math.PI / 2;
        const x = Math.cos(position) * radius;
        const y = Math.sin(position) * radius;
        label.style.transform = `translate(-50%, -50%) translate(${x}px, ${y}px)`;
    });
    requestAnimationFrame(animateWheel);
}

new ResizeObserver(layoutWheel).observe(wheel);
requestAnimationFrame(animateWheel);

window.addEventListener("keydown", (event) => {
    if (state?.phase !== 2 || event.code !== "Space" || event.ctrlKey || event.altKey || event.metaKey) return;
    event.preventDefault();
    if (event.repeat || revealedCount >= state.cities.length) return;
    revealedCount++;
    renderWheel();
});

function renderWheel() {
    const winners = new Set(state.winners || []);
    const signature = JSON.stringify([state.phase, state.cities, [...winners], revealedCount]);
    if (signature !== wheelSignature) {
        wheelSignature = signature;
        labels.replaceChildren();
        orbitLabels = state.cities.map((city, index) => {
            if (winners.has(city.id)) return null;
            const revealed = state.phase > 2 || (state.phase === 2 && index < revealedCount);
            const hasSlides = revealed && state.phase === 2 && city.slides_url;
            const label = document.createElement(hasSlides ? "a" : "span");
            if (hasSlides) {
                label.href = city.slides_url;
                label.target = "_blank";
                label.rel = "noopener noreferrer";
                label.setAttribute("aria-label", `Отвори презентацију за ${city.name}`);
            }
            label.className = "wheel-label";
            label.textContent = revealed ? city.name : "?";
            labels.append(label);
            return label;
        });
        layoutWheel();
        center.classList.toggle("winner", state.phase === 5);
        center.replaceChildren();
        if (state.phase === 5) {
            for (const city of state.cities.filter((item) => winners.has(item.id))) {
                const name = document.createElement("span");
                name.className = "winner-name";
                name.textContent = city.name;
                center.append(name);
            }
        } else if (!state.cities.length) {
            center.textContent = "Дедер предлог стави доле.";
        }
    }
}

function nextRank() {
    const used = new Set(ranking.values());
    for (let rank = 1; rank <= state.cities.length; rank++) {
        if (!used.has(rank)) return rank;
    }
    return null;
}

function updateRanks() {
    for (const [id, button] of rankButtons) {
        const rank = ranking.get(id);
        button.setAttribute("aria-pressed", String(rank !== undefined));
        button.querySelector(".rank-number").textContent = rank ?? "";
        button.setAttribute("aria-label", `${button.dataset.city}${rank ? `, место ${rank}` : ", без додељеног места"}`);
    }
    const next = nextRank();
    byId("rank-progress").textContent = next === null ? "Браво! Све си рангирао." : `Следеће место: ${next}`;
    submitBallot.disabled = busy || ranking.size !== state.cities.length || !state.cities.length;
}

function renderRanking() {
    const signature = JSON.stringify(state.cities);
    if (signature !== citySignature) {
        citySignature = signature;
        ranking = new Map();
        rankButtons = new Map();
        rankingList.replaceChildren();
        const cities = [...state.cities].sort((a, b) => a.name.localeCompare(b.name, "sr"));
        for (const city of cities) {
            const button = document.createElement("button");
            button.className = "rank-button";
            button.type = "button";
            button.dataset.city = city.name;
            const label = document.createElement("span");
            label.textContent = city.name;
            const number = document.createElement("span");
            number.className = "rank-number";
            number.setAttribute("aria-hidden", "true");
            button.append(label, number);
            button.addEventListener("click", () => {
                if (ranking.has(city.id)) ranking.delete(city.id);
                else ranking.set(city.id, nextRank());
                updateRanks();
            });
            rankButtons.set(city.id, button);
            rankingList.append(button);
        }
    }
    updateRanks();
    byId("ballot-count").textContent = `Предато гласова: ${state.ballots}`;
}

function renderVoters() {
    const proposals = state.phase <= 2;
    const voters = state.voters || [];
    byId("voter-bar").hidden = false;
    const signature = JSON.stringify([state.phase, voters]);
    if (signature === voterSignature) return;
    voterSignature = signature;
    const list = byId("voter-list");
    list.setAttribute("aria-label", proposals ? "Предати предлози" : "Ток гласања");
    list.replaceChildren();
    for (const voter of voters) {
        const item = document.createElement("li");
        const name = document.createElement("span");
        name.textContent = voter.nickname;
        const dot = document.createElement("span");
        dot.className = "voter-dot";
        dot.classList.toggle("voted", proposals || voter.voted);
        dot.classList.toggle("pending", state.phase === 3 && !voter.voted);
        dot.setAttribute("role", "img");
        dot.setAttribute("aria-label", proposals ? "Предлог је предат" : voter.voted ? "Глас је предат" : state.phase === 5 ? "Глас није предат" : "Чека се глас");
        item.append(name, dot);
        list.append(item);
    }
}

byId("reset-ranking").addEventListener("click", () => {
    ranking.clear();
    updateRanks();
});

function renderResults() {
    const names = new Map(state.cities.map((city) => [city.id, city.name]));
    const scoreRows = byId("score-rows");
    scoreRows.replaceChildren();
    for (const result of state.scores) {
        const row = document.createElement("tr");
        row.classList.toggle("winning-score", state.winners.includes(result.id));
        const name = document.createElement("td");
        name.textContent = result.name;
        const score = document.createElement("td");
        score.className = "score-points";
        score.textContent = result.score;
        const tiebreaker = document.createElement("td");
        tiebreaker.className = "score-tiebreaker";
        if (result.tiebreakers?.length) {
            const subscript = document.createElement("sub");
            subscript.textContent = result.tiebreakers.map(({rank, count}) => `(${rank}: ${count})`).join(" ");
            tiebreaker.append(subscript);
        }
        row.append(name, score, tiebreaker);
        scoreRows.append(row);
    }
    const votes = byId("individual-votes");
    votes.replaceChildren();
    for (const vote of state.votes) {
        const card = document.createElement("section");
        card.className = "individual-vote";
        const nickname = document.createElement("h3");
        nickname.textContent = vote.nickname;
        const list = document.createElement("ol");
        for (const city of vote.ranking) {
            const item = document.createElement("li");
            item.textContent = names.get(city);
            list.append(item);
        }
        card.append(nickname, list);
        votes.append(card);
    }
}

function applyState(data) {
    const previousState = state;
    const previousPhase = state?.phase;
    state = data;
    if (previousPhase !== state.phase) revealedCount = 0;
    const hasDetails = [1, 3, 5].includes(state.phase);
    board.classList.toggle("has-details", hasDetails);
    byId("details").hidden = !hasDetails;
    proposalForm.hidden = state.phase !== 1;
    ballotForm.hidden = state.phase !== 3;
    byId("results").hidden = state.phase !== 5;
    renderVoters();
    renderWheel();
    if (state.phase === 3) renderRanking();
    if (state.phase === 5 && (
        previousPhase !== 5 ||
        JSON.stringify([previousState.scores, previousState.winners]) !== JSON.stringify([state.scores, state.winners])
    )) renderResults();
    if (previousPhase && previousPhase !== state.phase && (state.phase === 5 || !hasDetails)) {
        window.scrollTo(0, 0);
    }
}

async function loadState() {
    if (busy || pendingPoll) return;
    pendingPoll = true;
    const version = mutationVersion;
    try {
        const response = await fetch("/api/state", { cache: "no-store" });
        if (!response.ok) throw new Error("Нема сигнала");
        const data = await response.json();
        if (!busy && version === mutationVersion) applyState(data);
        byId("connection").hidden = true;
    } catch {
        byId("connection").hidden = false;
        if (!state) center.textContent = "Лоадинг…";
    } finally {
        pendingPoll = false;
    }
}

async function submit(form, endpoint, data, message, success) {
    if (busy) return;
    busy = true;
    mutationVersion++;
    const button = form.querySelector(".submit");
    button.disabled = true;
    message.textContent = "Сејвује…";
    try {
        const response = await fetch(endpoint, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(data),
        });
        const result = await response.json();
        if (!response.ok) {
            message.textContent = result.error || "Нешто неће. Покушај поново.";
            return;
        }
        rememberNickname(data.nickname);
        byId("ballot-nickname").value = data.nickname;
        byId("proposal-nickname").value = data.nickname;
        message.textContent = success;
        applyState(result);
    } catch {
        message.textContent = "Нешто неће. Покушај поново.";
    } finally {
        busy = false;
        button.disabled = form === proposalForm && !selectedPlace;
        if (state?.phase === 3) updateRanks();
        loadState();
    }
}

proposalForm.addEventListener("submit", (event) => {
    event.preventDefault();
    if (!selectedPlace) return;
    submit(proposalForm, "/api/proposals", {
        nickname: byId("proposal-nickname").value,
        city: selectedPlace.query,
        place_id: selectedPlace.id,
        slides_url: byId("proposal-slides").value.trim(),
    }, byId("proposal-message"), "Браво!");
});

ballotForm.addEventListener("submit", (event) => {
    event.preventDefault();
    if (ranking.size !== state.cities.length) return;
    const ordered = [...ranking.entries()].sort((a, b) => a[1] - b[1]).map(([id]) => id);
    submit(ballotForm, "/api/ballots", {
        nickname: byId("ballot-nickname").value,
        ranking: ordered,
    }, byId("ballot-message"), "Твој глас је сачуван. Можеш га изменити док сви не гласају.");
});

loadState();
setInterval(loadState, 3000);
