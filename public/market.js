"use strict";

function drawQuotes(quotes) {
  const rows = Object.entries(quotes || {}).map(([key, value]) => ({symbol: key, ...value}));
  byId("quotes-body").replaceChildren(...rows.map(q => tableRow([
    q.symbol, numeric(q.bid) ? amount.format(q.bid) : "—",
    numeric(q.ask) ? amount.format(q.ask) : "—", dateLabel(q.observed_at)
  ], [1,2,3])));
  emptyMessage("quotes-empty", !rows.length, "Er zijn nog geen referentiekoersen vastgelegd.");
}

function articleLink(article, cited) {
  const item = node("li");
  let title = node("span", article.title || "Artikel");
  try {
    const url = new URL(article.url);
    if (url.protocol === "https:" || url.protocol === "http:") {
      title = node("a", article.title || "Artikel");
      title.href = url.href;
    }
  } catch { /* De titel blijft zichtbaar wanneer de oorspronkelijke URL ontbreekt. */ }
  const metadata = [article.source, dateLabel(article.published_at)];
  if (cited) metadata.push("Aangehaald in de beslissing");
  item.append(title, node("small", metadata.filter(Boolean).join(" · ")));
  return item;
}

function drawNews(events) {
  const latest = [...events].reverse().find(e => e.data?.decision?.origin);
  const news = latest?.data?.news;
  const decision = latest?.data?.decision;
  const articles = [...(news?.articles || [])].sort((a,b) => Date.parse(b.published_at) - Date.parse(a.published_at));
  const cited = new Set(decision?.evidence_ids || []);
  const shown = [...articles.filter(a => cited.has(a.id)), ...articles.filter(a => !cited.has(a.id))].slice(0, 6);
  setText("decision-origin", decision?.origin || "Nog geen beslissing");
  setText("news-time", latest ? dateLabel(latest.at) : "");
  setText("decision-reason", decision?.reason || "");
  byId("news-list").replaceChildren(...shown.map(a => articleLink(a, cited.has(a.id))));
  emptyMessage("news-empty", !articles.length, "Bij de laatste beschikbare beslissing zijn nog geen nieuwsartikelen gepubliceerd.");
}
