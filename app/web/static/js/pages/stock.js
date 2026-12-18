/* ============================================================
   stock.js —— 库存与流水
   ------------------------------------------------------------
   这是整个项目的技术核心页面：
     三个数字（在库 / 占用 / 可用）全部来自后端唯一的库存引擎；
     下面的流水表展示"这些数字是怎么累加出来的"。
   ============================================================ */

(function () {
  'use strict';
  const App = window.App;

  App.pages.stock = {
    title: '库存与流水',
    sub: '可用 = 在库 − 占用；所有数字由唯一的库存引擎算出',

    render: async function (root) {
      // 仓库和商品如果对照表里没有（第一次进来），现拉一次
      if (!App.refs.warehouses.length || !App.refs.skus.length) await App.loadRefs();

      const whs = App.refs.warehouses;
      const skus = App.refs.skus.filter((s) => !s.is_archived);

      if (!whs.length || !skus.length) {
        return App.fill(root, App.card({
          title: '还没有仓库或商品',
          body: App.empty('数据不全', '需要先有仓库和商品才能查库存。到"目录与关联"里创建，或运行 python seed.py 灌演示数据。'),
        }));
      }

      const state = {
        warehouse_id: whs[0].id,
        sku_id: skus[0].id,
      };

      const whSel = App.h('select', { class: 'select' },
        whs.map((w) => App.h('option', { value: w.id }, w.name))
      );
      const skuSel = App.h('select', { class: 'select' },
        skus.map((s) => App.h('option', { value: s.id }, s.name + '（' + s.code + '）'))
      );

      const metricsBox = App.h('div', { class: 'grid cols-3' });
      const ledgerBox = App.h('div', {});

      async function load() {
        state.warehouse_id = Number(whSel.value);
        state.sku_id = Number(skuSel.value);

        App.fill(metricsBox, App.loading());
        App.fill(ledgerBox, App.loading());

        try {
          const [snap, ledger] = await Promise.all([
            App.get('/api/stock/' + state.sku_id + App.qs({ warehouse_id: state.warehouse_id })),
            App.get('/api/stock/' + state.sku_id + '/ledger' + App.qs({
              warehouse_id: state.warehouse_id, limit: 100,
            })),
          ]);
          renderMetrics(snap);
          renderLedger(ledger);
        } catch (e) {
          App.fill(metricsBox, App.banner('', e.message || '查询失败', 'warn'));
          App.fill(ledgerBox);
        }
      }

      function renderMetrics(snap) {
        const available = Number(snap.available);
        App.fill(metricsBox,
          metric('在库', snap.on_hand, '流水累加出来的实物数量'),
          metric('占用', snap.reserved, '未发货的销售订单量'),
          metric('可用', snap.available, '在库 − 占用', 'accent', available < 0)
        );
      }

      function renderLedger(rows) {
        App.fill(ledgerBox, App.card({
          title: '库存流水（追加式账本）',
          desc: '只有新增，没有修改和删除——纠错靠追加一条反向流水',
          tight: true,
          body: App.table({
            empty: '这个仓库该商品还没有任何流水',
            emptyDesc: '去"订单"里做一次入库或发货，这里就会出现记录',
            columns: [
              { title: '时间', width: '120px', render: (r) => App.h('span', { class: 'cell-muted' }, App.dt(r.created_at)) },
              { title: '类型', width: '130px', render: (r) => App.pill('movement', r.movement_type) },
              {
                title: '数量', align: 'right', width: '110px',
                render: (r) => {
                  const n = Number(r.signed_quantity);
                  return App.h('span', {
                    class: 'num strong',
                    style: { color: n >= 0 ? 'var(--ok)' : 'var(--bad)' },
                  }, (n > 0 ? '+' : '') + App.num(n));
                },
              },
              {
                title: '关联单据', width: '170px',
                render: (r) => App.h('span', { class: 'mono cell-muted' }, r.ref_type + ' #' + r.ref_id),
              },
              { title: '原因', render: (r) => r.reason || App.h('span', { class: 'cell-muted' }, '—') },
            ],
            rows: rows,
          }),
        }));
      }

      whSel.addEventListener('change', load);
      skuSel.addEventListener('change', load);

      App.fill(root,
        App.card({
          title: '查哪个仓库的哪个商品',
          body: App.h('div', { class: 'grid cols-2' },
            App.h('div', { class: 'field', style: { marginBottom: 0 } },
              App.h('label', {}, '仓库'), whSel),
            App.h('div', { class: 'field', style: { marginBottom: 0 } },
              App.h('label', {}, '商品'), skuSel)
          ),
        }),
        App.h('div', { class: 'mt-18' }, metricsBox),
        App.h('div', { class: 'mt-18' },
          App.banner(
            '为什么这里不会算错',
            '库存数量不存在任何表字段里，而是每次由流水累加得出；全项目只有一个计算函数（stock_engine.snapshot）。' +
            '库存公式如果散落在多处 SQL 里各算各的，口径不一致就必然出错——同一批数据能被算出不同的可用数。'
            + '所以这里只保留这一个公式，其余地方一律调它。'
          )
        ),
        App.h('div', { class: 'mt-18' }, ledgerBox)
      );

      await load();
    },
  };

  function metric(label, value, note, cls, negative) {
    return App.h('div', { class: 'metric ' + (cls || '') + (negative ? ' negative' : '') },
      App.h('div', { class: 'metric-label' }, label),
      App.h('div', { class: 'metric-value' }, App.num(value)),
      App.h('div', { class: 'metric-note' }, note)
    );
  }
})();
