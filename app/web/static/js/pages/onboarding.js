/* ============================================================
   onboarding.js —— 开户与医院归属
   ------------------------------------------------------------
   对应原系统 Q1 缺陷：医院归哪个 SPD 是人工改数据库，没有流程也没有留痕。
   这里做成"申请 → 审核"的状态机，每一步都有状态和操作人。
   ============================================================ */

(function () {
  'use strict';
  const App = window.App;

  const FILTER = [
    { value: '', label: '全部状态' },
    { value: 'pending', label: '待审核' },
    { value: 'approved', label: '已生效' },
    { value: 'rejected', label: '已拒绝' },
  ];

  App.pages.onboarding = {
    title: '开户与归属',
    sub: '开户由 SPD 管理员发起；医院归属要走申请与审核',

    render: async function (root) {
      const canHospital = App.can('hospital_account', 'create');
      const canMerchant = App.can('merchant_account', 'create');
      const canApply = App.can('binding', 'create');
      const canApprove = App.can('binding', 'approve');

      const filters = {};
      const box = App.h('div', {});
      const barEl = App.h('div', {});

      const sel = App.h('select', { class: 'select' },
        FILTER.map((f) => App.h('option', { value: f.value }, f.label))
      );
      sel.addEventListener('change', () => { filters.status = sel.value; load(); });

      const actions = [];
      if (canApply) actions.push(App.btn('提交归属申请', { cls: 'primary', sm: true, icon: 'plus', onClick: apply }));
      if (canHospital) actions.push(App.btn('开医院户', { cls: 'soft', sm: true, icon: 'plus', onClick: () => openAccount('hospital') }));
      if (canMerchant) actions.push(App.btn('开商家户', { cls: 'soft', sm: true, icon: 'plus', onClick: () => openAccount('merchant') }));

      async function load() {
        App.fill(box, App.loading());
        try {
          const page = await App.get('/api/bindings' + App.qs({ status_filter: filters.status || '', size: 100 }));
          App.fill(box, App.card({
            tight: true,
            body: App.table({
              empty: '没有归属申请',
              emptyDesc: canApply ? '点右上角"提交归属申请"' : '医院提交申请后会出现在这里',
              columns: [
                { title: '医院', render: (r) => App.orgName(r.hospital_org_id) },
                { title: '申请归属的 SPD', render: (r) => App.orgName(r.spd_org_id) },
                { title: '状态', render: (r) => App.pill('binding', r.status) },
                { title: '申请说明', render: (r) => r.remark },
                { title: '拒绝原因', render: (r) => r.reject_reason },
                {
                  title: '操作', align: 'right',
                  render: (r) => (r.status === 'pending' && canApprove)
                    ? App.h('div', { class: 'btn-row', style: { justifyContent: 'flex-end' } },
                        App.btn('通过', { cls: 'soft', sm: true, onClick: () => approve(r) }),
                        App.btn('拒绝', { cls: 'danger', sm: true, onClick: () => reject(r) })
                      )
                    : null,
                },
              ],
              rows: page.items,
            }),
          }));
        } catch (e) {
          App.fill(box, App.card({ title: '加载失败', body: App.banner('', e.message, 'warn') }));
        }
      }

      async function approve(row) {
        const sure = await App.confirm({
          title: '审核通过',
          message: '通过后「' + App.orgName(row.hospital_org_id) + '」就归属「' + App.orgName(row.spd_org_id) + '」。一家医院只能有一个生效的归属。',
          confirmText: '确认通过',
        });
        if (!sure) return;
        try {
          await App.post('/api/bindings/' + row.id + '/approve');
          App.toast('归属已生效', 'ok');
          load();
        } catch (e) { App.toast(e.message, 'bad'); }
      }

      async function reject(row) {
        const ok = await App.formModal({
          title: '拒绝申请',
          submitText: '确认拒绝',
          fields: [{ name: 'reason', label: '拒绝原因', required: true, type: 'textarea', placeholder: '会显示给医院' }],
          onSubmit: (v) => App.post('/api/bindings/' + row.id + '/reject', { reason: v.reason }),
        });
        if (ok) { App.toast('已拒绝', 'ok'); load(); }
      }

      async function apply() {
        const spds = App.refs.orgs.filter((o) => o.org_type === 'spd');
        if (!spds.length) return App.toast('没有可选的 SPD', 'warn');
        const ok = await App.formModal({
          title: '提交归属申请',
          desc: '归属生效后，才能由该 SPD 为你建立销售关联、下单供货。',
          submitText: '提交申请',
          fields: [
            { name: 'spd_org_id', label: '申请归属的 SPD', type: 'select', required: true, options: App.options(spds) },
            { name: 'remark', label: '申请说明', type: 'textarea', placeholder: '选填' },
          ],
          onSubmit: (v) => App.post('/api/bindings', { spd_org_id: Number(v.spd_org_id), remark: v.remark }),
        });
        if (ok) { App.toast('申请已提交', 'ok', '等待 SPD 管理员审核'); load(); }
      }

      async function openAccount(kind) {
        const isH = kind === 'hospital';
        const ok = await App.formModal({
          title: isH ? '开医院户' : '开商家户',
          desc: '同时创建组织和第一个登录账号。密码用 bcrypt 哈希存储，不会明文入库。',
          submitText: '创建',
          fields: [
            { name: 'org_name', label: isH ? '医院名称' : '商家名称', required: true },
            { name: 'username', label: '登录用户名', required: true, placeholder: '例如 hospital_02' },
            { name: 'password', label: '初始密码', type: 'password', required: true, hint: '不少于 8 位' },
            isH ? { name: 'region_code', label: '区域编码', placeholder: '例如 120000' } : null,
          ].filter(Boolean),
          onSubmit: (v) => App.post(isH ? '/api/accounts/hospital' : '/api/accounts/merchant', {
            org_name: v.org_name, username: v.username, password: v.password,
            region_code: v.region_code || '',
          }),
        });
        if (ok) {
          App.toast('开户成功', 'ok', '现在可以用这个账号登录了');
          await App.loadRefs();
          load();
        }
      }

      App.fill(barEl, App.h('div', { class: 'filters' }, sel, App.h('span', { class: 'spacer' }), actions));

      // 筛选条放在卡片里，下面是表格
      const card = App.h('div', { class: 'card' }, barEl);
      App.fill(root, card, App.h('div', { class: 'mt-18' }, box),
        App.h('div', { class: 'mt-18' },
          App.banner('为什么归属要做成流程',
            '被分析的原系统里，"医院归哪个 SPD"是直接改数据库字段——没有申请、没有审核、没有留痕，' +
            '出了事查不到是谁改的。这里做成申请单：每一步都有状态、操作人和时间，而且"一家医院只能有一个生效归属"是用数据库的部分唯一索引保证的。')
        )
      );
      await load();
    },
  };
})();
