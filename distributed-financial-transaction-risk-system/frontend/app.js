(() => {
  'use strict';
  const $ = (selector) => document.querySelector(selector);
  const state = { token: localStorage.getItem('finguard_token'), user: null, accounts: [], transactions: [], reviews: [], events: [] };

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, (char) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
  }
  function money(minor, currency = 'INR') {
    return new Intl.NumberFormat('en-IN', { style: 'currency', currency, maximumFractionDigits: 2 }).format((Number(minor) || 0) / 100);
  }
  function dateLabel(value) {
    if (!value) return '—';
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? '—' : date.toLocaleString('en-IN', {day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit'});
  }
  function toast(message, type = 'success') {
    const node = document.createElement('div');
    node.className = `toast ${type}`;
    node.textContent = message;
    $('#toast-region').appendChild(node);
    setTimeout(() => node.remove(), 3600);
  }
  async function api(path, options = {}) {
    const headers = new Headers(options.headers || {});
    if (state.token) headers.set('Authorization', `Bearer ${state.token}`);
    if (options.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
    const response = await fetch(path, { ...options, headers });
    const data = response.status === 204 ? null : await response.json().catch(() => ({}));
    if (!response.ok) {
      if (response.status === 401) logout(false);
      throw new Error(data?.detail || data?.message || `Request failed (${response.status})`);
    }
    return data;
  }
  function setLoggedIn(isLoggedIn) {
    $('#login-view').classList.toggle('hidden', isLoggedIn);
    $('#app-view').classList.toggle('hidden', !isLoggedIn);
  }
  function logout(showMessage = true) {
    state.token = null;
    state.user = null;
    localStorage.removeItem('finguard_token');
    setLoggedIn(false);
    if (showMessage) toast('You have signed out.');
  }
  function showSection(name) {
    const labels = {overview:'Overview',transactions:'Transactions',risk:'Risk operations',accounts:'Accounts',events:'Event stream'};
    $('#page-title').textContent = labels[name] || 'Overview';
    document.querySelectorAll('.nav-link').forEach(link => link.classList.toggle('active', link.dataset.section === name));
    const target = {overview:'#overview-section',transactions:'#transactions-section',risk:'#risk-section',accounts:'#account-preview',events:'#events-section'}[name];
    if (target) $(target)?.scrollIntoView({behavior:'smooth',block:'start'});
  }
  async function login(email, password) {
    const result = await api('/api/auth/login', { method:'POST', body:JSON.stringify({email,password}) });
    state.token = result.access_token;
    state.user = result.user;
    localStorage.setItem('finguard_token', state.token);
    setLoggedIn(true);
    $('#sidebar-user-name').textContent = result.user.full_name;
    $('#sidebar-user-role').textContent = result.user.role;
    $('#greeting-title').textContent = `Good ${new Date().getHours() < 12 ? 'morning' : new Date().getHours() < 17 ? 'afternoon' : 'evening'}, ${result.user.full_name.split(' ')[0]}`;
    await loadDashboard();
  }
  async function loadDashboard() {
    try {
      const [summary, accounts, transactions, reviews, policy] = await Promise.all([
        api('/api/dashboard/summary'), api('/api/accounts'), api('/api/transactions?limit=50'), api('/api/reviews'), api('/api/risk/policy')
      ]);
      state.accounts = accounts; state.transactions = transactions; state.reviews = reviews;
      renderSummary(summary); renderAccounts(); renderTransactions(); renderReviews(); renderPolicy(policy);
      $('#review-nav-count').textContent = reviews.length;
      $('#review-count-pill').textContent = `${reviews.length} pending`;
      await loadEvents();
    } catch (error) { toast(error.message, 'error'); }
  }
  function renderSummary(summary) {
    $('#stat-total').textContent = summary.total_transactions.toLocaleString('en-IN');
    $('#stat-volume').textContent = money(summary.settled_volume_minor);
    $('#stat-review').textContent = summary.under_review.toLocaleString('en-IN');
    $('#stat-declined').textContent = summary.declined.toLocaleString('en-IN');
  }
  function renderAccounts() {
    const html = state.accounts.map((account, index) => `
      <div class="account-row">
        <div class="account-symbol">${index === 0 ? '▣' : index === 1 ? '◈' : '▤'}</div>
        <div class="account-details"><strong>${escapeHtml(account.display_name)}</strong><small>${escapeHtml(account.account_number)} · ${escapeHtml(account.currency)}</small></div>
        <div class="account-balance">${money(account.balance_minor, account.currency)}</div>
      </div>`).join('');
    $('#account-preview').innerHTML = html || '<div class="empty-state"><strong>No accounts available</strong></div>';
    const options = state.accounts.map(account => `<option value="${escapeHtml(account.id)}">${escapeHtml(account.display_name)} · ${escapeHtml(account.account_number)} · ${money(account.balance_minor)}</option>`).join('');
    $('#source-account').innerHTML = options;
    $('#destination-account').innerHTML = options;
    if (state.accounts.length > 1) $('#destination-account').selectedIndex = 1;
  }
  function statusMarkup(status) {
    const config = {SETTLED:['status-settled','Settled'],UNDER_REVIEW:['status-review','Under review'],DECLINED:['status-declined','Declined']};
    const [klass,label] = config[status] || ['status-review',status || 'Unknown'];
    return `<span class="status-pill ${klass}">${label}</span>`;
  }
  function riskMarkup(score) {
    const value = Number(score) || 0;
    const kind = value >= 80 ? 'high' : value >= 50 ? 'medium' : '';
    return `<div class="risk-inline"><div class="risk-bar ${kind}"><span style="width:${Math.min(value,100)}%"></span></div><span class="risk-number">${value}</span></div>`;
  }
  function renderTransactions() {
    const filter = $('#transaction-filter').value;
    const list = state.transactions.filter(tx => filter === 'ALL' || tx.status === filter);
    $('#transactions-body').innerHTML = list.length ? list.map(tx => `
      <tr><td><button class="ref-link" data-detail="${escapeHtml(tx.id)}">${escapeHtml(tx.reference)}</button></td>
      <td class="transfer-cell"><strong>${escapeHtml(tx.source_account)} → ${escapeHtml(tx.destination_account)}</strong><small>${escapeHtml(tx.description)}</small></td>
      <td class="amount-cell">${money(tx.amount_minor,tx.currency)}</td><td>${riskMarkup(tx.risk_score)}</td><td>${statusMarkup(tx.status)}</td><td>${dateLabel(tx.created_at)}</td></tr>`).join('') : '<tr><td colspan="6" class="empty-cell">No transactions match this filter.</td></tr>';
    $('#transaction-count').textContent = `Showing ${list.length} transaction${list.length === 1 ? '' : 's'}`;
  }
  function renderReviews() {
    if (!state.reviews.length) {
      $('#review-list').innerHTML = '<div class="empty-state"><span>✓</span><strong>You\'re all caught up</strong><p>No transactions are waiting for review.</p></div>';
      return;
    }
    $('#review-list').innerHTML = state.reviews.map(tx => `
      <div class="review-item"><div class="review-head"><strong>${escapeHtml(tx.reference)} · ${money(tx.amount_minor,tx.currency)}</strong>${statusMarkup(tx.status)}</div>
      <p>${escapeHtml(tx.description)} · ${escapeHtml(tx.counterparty_country)} · ${dateLabel(tx.created_at)}</p>
      <div class="review-meta"><span>Risk score <b>${tx.risk_score}/100</b></span><span>·</span><span>${escapeHtml(tx.merchant_category)}</span></div>
      <ul class="review-reasons">${(tx.risk_reasons || []).map(reason => `<li>${escapeHtml(reason)}</li>`).join('')}</ul>
      <div class="review-actions"><button class="btn btn-sm btn-approve" data-review="approve" data-id="${escapeHtml(tx.id)}">Approve &amp; settle</button><button class="btn btn-sm btn-reject" data-review="reject" data-id="${escapeHtml(tx.id)}">Reject</button><button class="btn btn-sm btn-ghost" data-detail="${escapeHtml(tx.id)}">Details</button></div></div>`).join('');
  }
  function renderPolicy(policy) {
    $('#policy-review').textContent = `${policy.review_threshold} / 100`;
    $('#policy-decline').textContent = `${policy.decline_threshold} / 100`;
    $('#review-meter').style.width = `${policy.review_threshold}%`;
    $('#decline-meter').style.width = `${policy.decline_threshold}%`;
  }
  async function loadEvents() {
    try {
      state.events = await api('/api/events?limit=12');
      $('#events-list').innerHTML = state.events.length ? state.events.map(event => `
        <div class="event-row"><div class="event-symbol">⌘</div><div class="event-main"><strong>${escapeHtml(event.event_type)}</strong><small>${escapeHtml(event.aggregate_id)} · Event ${escapeHtml(event.event_id.slice(0,8))}</small></div><div class="event-time">${dateLabel(event.processed_at)}</div></div>`).join('') : '<div class="muted small">No events processed yet. Complete a transfer to generate events.</div>';
    } catch (error) { $('#events-list').innerHTML = '<div class="muted small">Event worker is not connected yet. Transactions remain safely recorded in the outbox.</div>'; }
  }
  async function submitTransfer(event) {
    event.preventDefault();
    const source = $('#source-account').value;
    const destination = $('#destination-account').value;
    const amount = $('#transfer-amount').value;
    if (!source || !destination || source === destination) { toast('Choose two different accounts.', 'error'); return; }
    const button = $('#submit-transfer');
    button.disabled = true; button.innerHTML = '<span>Screening transaction…</span><span>↻</span>';
    try {
      const payload = {
        source_account_id:source, destination_account_id:destination, amount,
        currency:'INR', description:$('#transfer-description').value,
        merchant_category:$('#merchant-category').value,
        counterparty_country:$('#counterparty-country').value,
      };
      const result = await api('/api/transactions', {
        method:'POST', headers:{'Idempotency-Key':crypto.randomUUID()}, body:JSON.stringify(payload)
      });
      const tx = result.transaction;
      const box = $('#transfer-result');
      box.classList.remove('hidden');
      box.innerHTML = `<strong>${escapeHtml(tx.reference)} · ${escapeHtml(tx.status.replaceAll('_',' '))}</strong><p>${escapeHtml(tx.risk_reasons.join(' · '))}</p>`;
      box.style.borderColor = tx.status === 'SETTLED' ? '#cceee0' : tx.status === 'DECLINED' ? '#f5d7dc' : '#f2e2c5';
      toast(tx.status === 'SETTLED' ? 'Transfer settled and ledger entries posted.' : tx.status === 'UNDER_REVIEW' ? 'Transfer held for risk review.' : 'Transfer declined by risk policy.', tx.status === 'DECLINED' ? 'error' : 'success');
      $('#transfer-amount').value = '';
      await loadDashboard();
    } catch (error) { toast(error.message, 'error'); }
    finally { button.disabled = false; button.innerHTML = '<span>Validate &amp; process transfer</span><span>→</span>'; }
  }
  async function handleReview(action, id) {
    const note = action === 'approve' ? 'Approved by operations after review' : 'Rejected by operations after review';
    if (!window.confirm(`${action === 'approve' ? 'Approve and settle' : 'Reject'} this transaction?`)) return;
    try {
      const tx = await api(`/api/reviews/${encodeURIComponent(id)}/decision`, {method:'POST',body:JSON.stringify({decision:action,note})});
      toast(`Transaction ${tx.status.toLowerCase().replaceAll('_',' ')}.`, 'success');
      await loadDashboard();
    } catch (error) { toast(error.message, 'error'); }
  }
  async function showDetails(id) {
    try {
      const tx = await api(`/api/transactions/${encodeURIComponent(id)}`);
      $('#detail-title').textContent = tx.reference;
      const entries = tx.ledger_entries.length ? tx.ledger_entries.map(entry => `<div class="detail-box"><small>${escapeHtml(entry.entry_type)} · ${escapeHtml(entry.account_id.slice(0,8))}</small><strong>${money(entry.amount_minor,entry.currency)} · Balance ${money(entry.balance_after_minor,entry.currency)}</strong></div>`).join('') : '<p class="muted">No ledger entries have been posted for this transaction.</p>';
      $('#detail-content').innerHTML = `<div class="detail-grid"><div class="detail-box"><small>Amount</small><strong>${money(tx.amount_minor,tx.currency)}</strong></div><div class="detail-box"><small>Status</small><strong>${escapeHtml(tx.status)}</strong></div><div class="detail-box"><small>Risk score</small><strong>${tx.risk_score} / 100 · ${escapeHtml(tx.risk_decision)}</strong></div><div class="detail-box"><small>Counterparty country</small><strong>${escapeHtml(tx.counterparty_country)}</strong></div><div class="detail-box"><small>From</small><strong>${escapeHtml(tx.source_account)}</strong></div><div class="detail-box"><small>To</small><strong>${escapeHtml(tx.destination_account)}</strong></div></div><div class="detail-reasons"><b>Risk signals</b><br>${tx.risk_reasons.map(escapeHtml).join('<br>')}</div><h3 style="font:700 11px Manrope;margin:17px 0 9px">Ledger postings</h3><div class="detail-grid">${entries}</div><p class="muted" style="margin-top:13px">Created ${dateLabel(tx.created_at)} · ${escapeHtml(tx.description)}</p>`;
      $('#detail-modal').classList.remove('hidden');
    } catch (error) { toast(error.message,'error'); }
  }

  $('#login-form').addEventListener('submit', async event => {
    event.preventDefault(); $('#login-error').textContent = '';
    try { await login($('#login-email').value.trim(), $('#login-password').value); }
    catch (error) { $('#login-error').textContent = error.message; }
  });
  $('#logout-btn').addEventListener('click', () => logout());
  $('#refresh-btn').addEventListener('click', loadDashboard);
  $('#transfer-form').addEventListener('submit', submitTransfer);
  $('#transaction-filter').addEventListener('change', renderTransactions);
  document.addEventListener('click', event => {
    const nav = event.target.closest('[data-section], [data-section-link]');
    if (nav) { event.preventDefault(); showSection(nav.dataset.section || nav.dataset.sectionLink); }
    const detail = event.target.closest('[data-detail]');
    if (detail) showDetails(detail.dataset.detail);
    const review = event.target.closest('[data-review]');
    if (review) handleReview(review.dataset.review, review.dataset.id);
    if (event.target.closest('[data-close-modal]')) $('#detail-modal').classList.add('hidden');
  });
  document.addEventListener('keydown', event => { if (event.key === 'Escape') $('#detail-modal').classList.add('hidden'); });

  async function boot() {
    if (!state.token) { setLoggedIn(false); return; }
    try {
      state.user = await api('/api/auth/me');
      setLoggedIn(true);
      $('#sidebar-user-name').textContent = state.user.full_name;
      $('#sidebar-user-role').textContent = state.user.role;
      $('#greeting-title').textContent = `Good ${new Date().getHours() < 12 ? 'morning' : new Date().getHours() < 17 ? 'afternoon' : 'evening'}, ${state.user.full_name.split(' ')[0]}`;
      await loadDashboard();
    } catch (_) { logout(false); }
  }
  $('#day-label').textContent = new Date().toLocaleDateString('en-IN', {weekday:'long'}).toUpperCase();
  boot();
  // Poll the operational views periodically; Redis Streams remains the event transport.
  window.setInterval(() => { if (state.token && !document.hidden) loadDashboard(); }, 15000);
})();
