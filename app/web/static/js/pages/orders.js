/* ============================================================
   orders.js —— 订单（销售订单 / 采购订单）
   ------------------------------------------------------------
   这一页最能体现"货和钱分离"：
     履约状态（货走到哪了）和资金状态（钱走到哪了）是两列独立的标签，
     发货不会让资金状态变绿——只有财务登记回款才会。
   ============================================================ */

(function () {
  'use strict';
  const App = window.App;

  const FULFILL_FILTER = [
    { value: '', label: '全部状态' },
    { value: 'confirmed', label: '已确认（待发/待入）' },
    { value: 'partially_shipped', label: '部分发货 / 部分入库' },
    { value: 'shipped', label: '已完成' },
    { value: 'cancelled', label: '已取消' },
  ];

  App.pages.orders = {
    title: '订单',
    sub: '履约轴与资金轴独立流转，发货不等于收款',

    render: async function (root) {
      const canSales = App.can('sales_order', 'read');
      const canSupply = App.can('supply_order', 'read');

      const state = { tab: canSales ? 'sales' : 'supply', status: '' };
      const box = App.h('div', {});

      const tabs = [];
      if (canSales) tabs.push({ id: 'sales', label: '销售订单（医院 → SPD）' });
      if (canSupply) tabs.push({ id: 'supply', label: '采购订单（SPD → 商家）' });

      const statusSel = App.h('select', { class: 'select' },
        FULFILL_FILTER.map((f) => App.h('option', { value: f.value }, f.label))
      );
      statusSel.addEventListener('change', () => { state.status = statusSel.value; load(); });

      const tabsEl = App.h('div', {});
      const filtersEl = App.h('div', {});

      function renderChrome() {
        App.fill(tabsEl, App.tabs({
          items: tabs, active: state.tab,
          onChange: (id) => { state.tab = id; renderChrome(); load(); },
        }));

        const actions = [App.btn('刷新', { icon: 'refresh', sm: true, onClick: load })];
        if (state.tab === 'sales' && App.can('sales_order', 'place_order')) {
          actions.push(App.btn('下销售订单', { cls: 'primary', icon: 'plus', sm: true, onClick: createSalesOrder }));
        }
        if (state.tab === 'supply' && App.can('supply_order', 'place_order')) {
          actions.push(App.btn('下采购订单', { cls: 'primary', icon: 'plus', sm: true, onClick: createSupplyOrder }));
        }

        App.fill(filtersEl,
          App.h('div', { class: 'filters' }, statusSel, App.h('span', { class: 'spacer' }), actions)
        );
      }

      async function load() {
        App.fill(box, App.loading());
        try {
          if (state.tab === 'sales') {
            const page = await App.get('/api/sales-orders' + App.qs({ status_filter: state.status, size: 100 }));
            App.fill(box, App.card({
              tight: true,
              body: App.table({
                empty: '没有销售订单',
                emptyDesc: '点右上角"下销售订单"创建一张',
                onRow: (r) => openSalesDrawer(r.id),
                columns: [
                  { title: '订单号', render: (r) => App.h('span', { class: 'mono' }, r.order_no) },
                  { title: '医院', render: (r) => App.orgName(r.hospital_org_id) },
                  { title: '供货 SPD', render: (r) => App.orgName(r.spd_org_id) },
                  { title: '履约（货）', render: (r) => App.pill('fulfillment', r.fulfillment_status) },
                  { title: '资金（钱）', render: (r) => App.pill('payment', r.payment_status) },
                  { title: '总额', align: 'right', render: (r) => App.money(r.total_amount) },
                  { title: '已收', align: 'right', render: (r) => App.money(r.paid_amount) },
                ],
                rows: page.items,
              }),
            }));
          } else {
            const page = await App.get('/api/supply-orders' + App.qs({ status_filter: state.status, size: 100 }));
            App.fill(box, App.card({
              tight: true,
              body: App.table({
                empty: '没有采购订单',
                emptyDesc: '点右上角"下采购订单"创建一张',
                onRow: (r) => openSupplyDrawer(r.id),
                columns: [
                  { title: '订单号', render: (r) => App.h('span', { class: 'mono' }, r.order_no) },
                  { title: '商家', render: (r) => App.orgName(r.merchant_org_id) },
                  { title: '采购 SPD', render: (r) => App.orgName(r.spd_org_id) },
                  { title: '履约（货）', render: (r) => App.pill('fulfillment', r.fulfillment_status) },
                  { title: '总额', align: 'right', render: (r) => App.money(r.total_amount) },
                ],
                rows: page.items,
              }),
            }));
          }
        } catch (e) {
          App.fill(box, App.card({ title: '加载失败', body: App.banner('', e.message, 'warn') }));
        }
      }

      /* ---------- 销售订单详情抽屉 ---------- */
      async function openSalesDrawer(orderId) {
        const d = App.drawer({ title: '销售订单', body: App.loading() });
        try {
          const detail = await App.get('/api/sales-orders/' + orderId);
          const o = detail.order;
          const lines = detail.lines;
          const outstanding = Number(o.total_amount) - Number(o.paid_amount);

          const actions = [];
          if (App.can('sales_order', 'ship')) {
            actions.push(App.btn('发货', { cls: 'primary', icon: 'box', onClick: () => shipModal(o, lines) }));
          }
          if (App.can('finance', 'settle')) {
            actions.push(App.btn('登记回款', { cls: 'soft', icon: 'finance', onClick: () => payModal(o, outstanding) }));
          }
          if (App.can('sales_order', 'delete') &&
              o.fulfillment_status !== 'shipped' && o.fulfillment_status !== 'cancelled') {
            actions.push(App.btn('取消订单', { cls: 'danger', onClick: () => cancelOrder(o) }));
          }

          App.fill(d.body,
            App.h('dl', { class: 'kv' },
              kv('订单号', App.h('span', { class: 'mono' }, o.order_no)),
              kv('医院', App.orgName(o.hospital_org_id)),
              kv('供货 SPD', App.orgName(o.spd_org_id) + '（交易主体，下单时锁定）'),
              kv('履约（货）', App.pill('fulfillment', o.fulfillment_status)),
              kv('资金（钱）', App.pill('payment', o.payment_status)),
              kv('总额', App.money(o.total_amount)),
              kv('已收 / 未收', App.money(o.paid_amount) + ' / ' + App.money(outstanding)),
              kv('备注', o.remark || '—')
            ),
            App.sectionTitle('订单行'),
            App.table({
              empty: '没有订单行',
              columns: [
                { title: '商品', render: (l) => App.skuName(l.sku_id) },
                { title: '订购', align: 'right', render: (l) => App.num(l.quantity) },
                { title: '已发', align: 'right', render: (l) => App.num(l.shipped_quantity) },
                { title: '待发', align: 'right', render: (l) => App.num(Number(l.quantity) - Number(l.shipped_quantity)) },
                { title: '单价', align: 'right', render: (l) => App.money(l.unit_price) },
                { title: '状态', render: (l) => l.is_cancelled ? App.pill('fulfillment', 'cancelled') : '正常' },
              ],
              rows: lines,
            }),
            App.sectionTitle('可执行的操作'),
            actions.length
              ? App.h('div', { class: 'btn-row' }, actions)
              : App.banner('', '当前身份对这张订单没有可执行的操作。', 'neutral'),
            App.h('div', { class: 'mt-18' },
              App.banner('货和钱是两条独立的轴',
                '发货只改履约状态；只有"登记回款"（财务动作）才会改资金状态。' +
                '所以"已发货但未收款"是完全正常的状态——医院有账期。')
            )
          );
        } catch (e) {
          App.fill(d.body, App.banner('', e.message, 'warn'));
        }

        async function refresh() {
          d.close();
          await load();
        }

        async function shipModal(o, lines) {
          const shippable = lines.filter((l) => !l.is_cancelled && Number(l.quantity) > Number(l.shipped_quantity));
          if (!shippable.length) return App.toast('没有待发货的订单行', 'warn');
          if (!App.refs.warehouses.length) return App.toast('还没有仓库，请先创建仓库', 'warn');

          const ok = await App.formModal({
            title: '发货',
            desc: '从哪个仓库发、发多少。发货不会改变收款状态。',
            submitText: '确认发货',
            fields: [
              {
                name: 'line_id', label: '订单行', type: 'select', required: true,
                options: shippable.map((l) => ({
                  value: l.id,
                  label: App.skuName(l.sku_id) + ' · 待发 ' + App.num(Number(l.quantity) - Number(l.shipped_quantity)),
                })),
              },
              { name: 'quantity', label: '本次发货数量', type: 'number', required: true, value: 1, step: 'any' },
              {
                name: 'warehouse_id', label: '发货仓库', type: 'select', required: true,
                options: App.options(App.refs.warehouses),
              },
            ],
            onSubmit: (v) => App.post('/api/sales/ship', {
              order_id: o.id,
              line_id: Number(v.line_id),
              quantity: Number(v.quantity),
              warehouse_id: Number(v.warehouse_id),
            }),
          });
          if (ok) { App.toast('已发货', 'ok', '履约状态已更新，收款状态未受影响'); refresh(); }
        }

        async function payModal(o, outstanding) {
          const ok = await App.formModal({
            title: '登记回款',
            desc: '这是唯一能改变资金状态的动作。金额不能超过未收金额。',
            submitText: '确认登记',
            fields: [
              { name: 'amount', label: '本次收款金额', type: 'number', required: true,
                value: outstanding > 0 ? outstanding : '', step: '0.01', hint: '未收金额：' + App.money(outstanding) },
              { name: 'voucher_no', label: '银行流水号', required: true, placeholder: '例如 BK20261217001' },
              { name: 'remark', label: '备注', type: 'textarea', placeholder: '选填' },
            ],
            onSubmit: (v) => App.post('/api/finance/inbound', {
              sales_order_id: o.id, amount: String(v.amount), voucher_no: v.voucher_no, remark: v.remark,
            }),
          });
          if (ok) { App.toast('回款已登记', 'ok', '资金状态由实际到账金额决定'); refresh(); }
        }

        async function cancelOrder(o) {
          const ok = await App.formModal({
            title: '取消订单',
            desc: '只能取消未发货的订单；已发货只能走逆向流程。',
            submitText: '确认取消',
            fields: [
              { name: 'reason', label: '取消原因（不少于 5 个字）', type: 'textarea', required: true,
                placeholder: '例如：医院改期，暂不需要该批次' },
            ],
            onSubmit: (v) => App.post('/api/sales-orders/' + o.id + '/cancel', { reason: v.reason }),
          });
          if (ok) { App.toast('订单已取消', 'ok', '订单行标记为已取消，库存占用自动归零'); refresh(); }
        }
      }

      /* ---------- 采购订单详情抽屉 ---------- */
      async function openSupplyDrawer(orderId) {
        const d = App.drawer({ title: '采购订单', body: App.loading() });
        try {
          const detail = await App.get('/api/supply-orders/' + orderId);
          const o = detail.order;
          const lines = detail.lines;

          const actions = [];
          if (App.can('supply_order', 'receive')) {
            actions.push(App.btn('入库', { cls: 'primary', icon: 'box', onClick: () => receiveModal(o, lines) }));
          }

          App.fill(d.body,
            App.h('dl', { class: 'kv' },
              kv('订单号', App.h('span', { class: 'mono' }, o.order_no)),
              kv('商家', App.orgName(o.merchant_org_id)),
              kv('采购 SPD', App.orgName(o.spd_org_id)),
              kv('履约（货）', App.pill('fulfillment', o.fulfillment_status)),
              kv('总额', App.money(o.total_amount)),
              kv('备注', o.remark || '—')
            ),
            App.sectionTitle('订单行'),
            App.table({
              empty: '没有订单行',
              columns: [
                { title: '商品', render: (l) => App.skuName(l.sku_id) },
                { title: '采购', align: 'right', render: (l) => App.num(l.quantity) },
                { title: '已入库', align: 'right', render: (l) => App.num(l.received_quantity) },
                { title: '待入库', align: 'right', render: (l) => App.num(Number(l.quantity) - Number(l.received_quantity)) },
                { title: '单价', align: 'right', render: (l) => App.money(l.unit_price) },
              ],
              rows: lines,
            }),
            App.sectionTitle('可执行的操作'),
            actions.length
              ? App.h('div', { class: 'btn-row' }, actions)
              : App.banner('', '当前身份对这张订单没有可执行的操作。', 'neutral')
          );
        } catch (e) {
          App.fill(d.body, App.banner('', e.message, 'warn'));
        }

        async function receiveModal(o, lines) {
          const pending = lines.filter((l) => Number(l.quantity) > Number(l.received_quantity));
          if (!pending.length) return App.toast('没有待入库的订单行', 'warn');
          if (!App.refs.warehouses.length) return App.toast('还没有仓库，请先创建仓库', 'warn');

          const ok = await App.formModal({
            title: '入库',
            desc: '入库会写一条库存流水——库存数字就是靠这些流水累加出来的。',
            submitText: '确认入库',
            fields: [
              {
                name: 'line_id', label: '订单行', type: 'select', required: true,
                options: pending.map((l) => ({
                  value: l.id,
                  label: App.skuName(l.sku_id) + ' · 待入库 ' + App.num(Number(l.quantity) - Number(l.received_quantity)),
                })),
              },
              { name: 'quantity', label: '本次入库数量', type: 'number', required: true, value: 1, step: 'any' },
              { name: 'warehouse_id', label: '入库仓库', type: 'select', required: true,
                options: App.options(App.refs.warehouses) },
            ],
            onSubmit: (v) => App.post('/api/supply/receive', {
              order_id: o.id, line_id: Number(v.line_id),
              quantity: Number(v.quantity), warehouse_id: Number(v.warehouse_id),
            }),
          });
          if (ok) { App.toast('已入库', 'ok', '可以到"库存与流水"看数字变化'); d.close(); load(); }
        }
      }

      /* ---------- 下单 ---------- */
      async function createSalesOrder() {
        const page = await App.get('/api/sales-relations?size=100').catch(() => ({ items: [] }));
        const rels = page.items;
        if (!rels.length) {
          return App.toast('还没有销售关联', 'warn', '先让 SPD 管理员在"目录与关联"里建立销售关联');
        }

        const res = await lineModal({
          title: '下销售订单',
          desc: '选择销售关联（决定了商品、价格和交易主体）+ 数量。缺货也能下单，系统会告诉你差多少。',
          options: rels.map((r) => ({
            value: r.id, ref: r,
            label: App.skuName(r.sku_id) + ' · ' + App.orgName(r.hospital_org_id) + ' · ' + App.money(r.sale_price),
          })),
          submitText: '提交订单',          onSubmit: (picked, remark) => {
            const first = picked[0].ref;
            return App.post('/api/sales-orders', {
              spd_org_id: first.spd_org_id,
              remark: remark,
              lines: picked.map((p) => ({
                sku_id: p.ref.sku_id,
                sales_relation_id: p.ref.id,
                quantity: p.qty,
              })),
            });
          },
        });

        if (res) {
          const shortages = res.shortages || [];
          if (shortages.length) {
            App.toast('下单成功，但有缺货', 'warn',
              shortages.map((s) => App.skuName(s.sku_id) + ' 差 ' + App.num(s.shortfall)).join('；') +
              ' —— 到"缺货需求"提需求单');
          } else {
            App.toast('下单成功', 'ok', '库存充足，可以直接发货');
          }
          load();
        }
      }

      async function createSupplyOrder() {
        const page = await App.get('/api/supply-relations?size=100').catch(() => ({ items: [] }));
        const rels = page.items;
        if (!rels.length) {
          return App.toast('还没有供应关联', 'warn', '先让厂商在"目录与关联"里建立供应关联');
        }

        const res = await lineModal({
          title: '下采购订单',
          desc: '选择供应关联（决定了商品、供货商家和进价）+ 数量。',
          options: rels.map((r) => ({
            value: r.id, ref: r,
            label: App.skuName(r.sku_id) + ' · ' + App.orgName(r.merchant_org_id) + ' · 收购价 ' + App.money(r.cost_price),
          })),
          submitText: '提交订单',
          onSubmit: (picked, remark) => {
            const first = picked[0].ref;
            return App.post('/api/supply-orders', {
              merchant_org_id: first.merchant_org_id,
              remark: remark,
              lines: picked.map((p) => ({
                sku_id: p.ref.sku_id,
                supply_relation_id: p.ref.id,
                quantity: p.qty,
              })),
            });
          },
        });
        if (res) { App.toast('采购订单已创建', 'ok', '到货后做"入库"'); load(); }
      }

      App.fill(root,
        App.h('div', { class: 'card' }, tabsEl, filtersEl),
        App.h('div', { class: 'mt-18' }, box)
      );
      renderChrome();
      await load();
    },
  };

  function kv(label, value) {
    return [App.h('dt', {}, label), App.h('dd', {}, value)];
  }

  /**
   * "多行明细"弹窗：可以添加多行，每行是"选一项 + 填数量"。
   * 返回 Promise：成功 resolve(后端响应)，取消 resolve(null)。
   */
  function lineModal(opts) {
    return new Promise((resolve) => {
      const rows = [];
      const listEl = App.h('div', {});
      const errBox = App.h('div', { class: 'form-error', style: { display: 'none' } });
      const remark = App.h('textarea', { class: 'textarea', placeholder: '选填' });

      function addRow() {
        const sel = App.h('select', { class: 'select' },
          opts.options.map((o) => App.h('option', { value: o.value }, o.label))
        );
        const qty = App.h('input', { class: 'input', type: 'number', min: '1', step: 'any', value: '1' });
        const del = App.h('button', { class: 'icon-btn', html: App.icon.x, title: '删除这一行' });
        const row = {
          sel: sel, qty: qty,
          el: App.h('div', { class: 'row', style: { marginBottom: '10px' } },
            App.h('div', { style: { flex: '1', minWidth: '0' } }, sel),
            App.h('div', { style: { width: '110px' } }, qty),
            del
          ),
        };
        del.addEventListener('click', () => {
          row.el.remove();
          rows.splice(rows.indexOf(row), 1);
          if (!rows.length) addRow();
        });
        rows.push(row);
        listEl.appendChild(row.el);
      }
      addRow();

      const addBtn = App.btn('添加一行', { cls: 'ghost', sm: true, icon: 'plus', onClick: addRow });
      const submit = App.h('button', { class: 'btn primary' }, opts.submitText || '提交');
      const cancel = App.h('button', { class: 'btn ghost' }, '取消');

      const m = App.modal({
        title: opts.title,
        desc: opts.desc,
        width: 620,
        body: App.h('div', {},
          errBox,
          App.h('div', { class: 'field' },
            App.h('label', {}, '订单行'),
            listEl,
            addBtn
          ),
          App.h('div', { class: 'field' }, App.h('label', {}, '备注'), remark)
        ),
        footer: [cancel, submit],
      });

      cancel.addEventListener('click', () => { m.close(); resolve(null); });

      submit.addEventListener('click', async () => {
        const picked = rows.map((r) => ({
          ref: opts.options.find((o) => String(o.value) === r.sel.value).ref,
          qty: Number(r.qty.value),
        }));
        if (!picked.length || picked.some((p) => !p.qty || p.qty <= 0)) {
          errBox.textContent = '每一行的数量都必须大于 0';
          errBox.style.display = 'block';
          return;
        }
        errBox.style.display = 'none';
        submit.disabled = true;
        submit.textContent = '提交中…';
        try {
          const res = await opts.onSubmit(picked, remark.value);
          m.close();
          resolve(res);
        } catch (e) {
          errBox.textContent = e.message || '提交失败';
          errBox.style.display = 'block';
          submit.disabled = false;
          submit.textContent = opts.submitText || '提交';
        }
      });
    });
  }
})();
