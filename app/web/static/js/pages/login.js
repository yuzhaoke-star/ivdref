/* ============================================================
   login.js —— 登录页
   ============================================================ */

(function () {
  'use strict';
  const App = window.App;

  // 演示账号：点一下自动填用户名、密码和 SPD 模式。
  // ★ 把密码写进前端只因为这个项目是本机演示用，账号是公开的测试号。
  //   真实系统绝不能这么做——真实系统里密码只在服务端校验，前端永远拿不到。
  const DEMO = [
    { u: 'spd_admin', label: 'SPD 管理员', role: 'admin', p: 'IvDref@2026' },
    { u: 'spd_operator', label: 'SPD 操作员', role: 'operator', p: 'IvDref@2026' },
    { u: 'hospital_demo', label: '医院', role: '', p: 'IvDref@2026' },
    { u: 'vendor_demo', label: '厂商', role: '', p: 'IvDref@2026' },
    { u: 'merchant_demo', label: '商家', role: '', p: 'IvDref@2026' },
  ];

  App.renderLogin = function (root) {
    const errBox = App.h('div', { class: 'form-error', style: { display: 'none' } });
    const username = App.h('input', { class: 'input', placeholder: '例如 spd_admin', autocomplete: 'username' });
    const password = App.h('input', { class: 'input', type: 'password', placeholder: '点下方快捷按钮可自动填入', autocomplete: 'current-password' });
    const roleSel = App.h('select', { class: 'select' },
      App.h('option', { value: '' }, '不指定（非 SPD 账号）'),
      App.h('option', { value: 'operator' }, 'SPD 操作员模式'),
      App.h('option', { value: 'admin' }, 'SPD 管理员模式')
    );
    const submit = App.h('button', { class: 'btn primary block' }, '登录');

    async function doLogin() {
      const body = {
        username: username.value.trim(),
        password: password.value,
        role: roleSel.value,
      };
      if (!body.username || !body.password) {
        errBox.textContent = '请输入用户名和密码';
        errBox.style.display = 'block';
        return;
      }
      errBox.style.display = 'none';
      submit.disabled = true;
      submit.textContent = '登录中…';
      try {
        const res = await App.post('/auth/login', body);
        App.state.session = {
          token: res.access_token,
          role: res.role,
          org_id: res.org_id,
          username: body.username,
        };
        App.saveSession(App.state.session);
        location.hash = '#/dashboard';
        await App.boot();
      } catch (e) {
        errBox.textContent = e.message || '登录失败';
        errBox.style.display = 'block';
        submit.disabled = false;
        submit.textContent = '登录';
      }
    }

    submit.addEventListener('click', doLogin);
    [username, password].forEach((el) =>
      el.addEventListener('keydown', (e) => { if (e.key === 'Enter') doLogin(); })
    );

    const chips = App.h('div', { class: 'demo-chips' },
      DEMO.map((d) =>
        App.h('span', {
          class: 'chip',
          onclick: () => {
            username.value = d.u;
            password.value = d.p;
            roleSel.value = d.role;
          },
        }, d.label)
      )
    );

    const card = App.h('div', { class: 'login-card' },
      App.h('h2', {}, '登录'),
      App.h('div', { class: 'sub' }, '体外诊断供应链管理 · 参考实现'),
      errBox,
      App.h('div', { class: 'field' }, App.h('label', {}, '用户名'), username),
      App.h('div', { class: 'field' }, App.h('label', {}, '密码'), password),
      App.h('div', { class: 'field' },
        App.h('label', {}, 'SPD 模式'),
        roleSel,
        App.h('div', { class: 'hint' }, 'SPD 账号必须指定模式；其他账号留"不指定"即可。权限由服务端判定。')
      ),
      submit,
      App.h('div', { class: 'demo-accounts' },
        App.h('div', { class: 'demo-label' }, '演示账号（点一下自动填入用户名、密码和模式，再点登录）'),
        chips
      )
    );

    const aside = App.h('div', { class: 'login-aside' },
      App.h('div', {},
        App.h('div', { class: 'brand', style: { padding: '0 0 28px' } },
          App.h('div', { class: 'brand-mark', html: App.icon.box }),
          App.h('div', {},
            App.h('div', { class: 'brand-name' }, 'IVD 供应链'),
            App.h('div', { class: 'brand-sub' }, '参考实现')
          )
        ),
        App.h('h1', {}, '把"库存算错、钱货绑定、删单无法冲回"从设计上根治。'),
        App.h('div', { class: 'lead' },
          '这套系统按 IVD 供应链的典型业务规则从零实现：保留业务主干，' +
          '并把常见的 8 类设计问题逐个从架构层面规避掉。'
        ),
        App.h('div', { class: 'login-points' },
          point('Q3', '库存口径单一来源', '所有库存数字只由一个引擎从流水累加得出，不存在第二个公式。'),
          point('Q4', '货和钱彻底分离', '履约轴与资金轴各自独立流转，发货不会自动等于已收款。'),
          point('Q8', '逆向是一等公民', '库存只能被追加的反向流水抵消，历史流水永不修改。'),
          point('Q2', '交易主体锁定', '订单由谁供货在下单时定死，不会因为"谁有货"被悄悄换掉。')
        )
      ),
      App.h('div', { class: 'login-foot' }, '本地开发环境 · 仅供演示与学习')
    );

    function point(code, title, desc) {
      return App.h('div', { class: 'login-point' },
        App.h('div', { class: 'dot' }, code.replace('Q', '')),
        App.h('div', {},
          App.h('div', { class: 'p-title' }, title),
          App.h('div', { class: 'p-desc' }, desc)
        )
      );
    }

    App.fill(root, App.h('div', { class: 'login-page' }, aside, App.h('div', { class: 'login-main' }, card)));
  };
})();
