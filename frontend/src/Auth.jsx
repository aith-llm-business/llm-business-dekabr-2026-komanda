import React, {useEffect, useRef, useState} from "react";
import {ArrowRight, Check, Eye, EyeOff, KeyRound, Mail, UserRound, ShieldCheck} from "lucide-react";
import {api, Brand, Busy, Dialog} from "./common";
import {useArtwork} from "./useArtwork";
import "./auth.css";

function Field({id, label, icon:Icon, type="text", ...rest}) {
  const [visible, setVisible] = useState(false);
  const secret = type === "password";
  return <div className="auth-field">
    <label htmlFor={id}>{label}</label>
    <div>
      <Icon aria-hidden="true" size={18}/>
      <input id={id} type={visible ? "text" : type} name={id} required {...rest}/>
      {secret && <button className="icon-btn" type="button" aria-controls={id}
        aria-label={(visible ? "Скрыть" : "Показать") + (id === "repeat" ? " повтор пароля" : " пароль")}
        onClick={() => setVisible(value => !value)}>
        {visible ? <EyeOff size={19}/> : <Eye size={19}/>}
      </button>}
    </div>
  </div>;
}

function ContractArt() {
  return <div className="doc-art" aria-hidden="true">
    <div className="art-stack"/>
    <div className="art-sheet">
      <div className="art-head"><img width="23" height="23" src="/assets/mark.svg" alt=""/><b>Договор</b></div>
      <div className="art-lines"><i/><i/><i/><i/></div>
      <div className="art-lines"><i/><i/><i/></div>
      <div className="art-sign"/>
    </div>
    <div className="art-check"><Check size={43} strokeWidth={3}/></div>
  </div>;
}

export default function Auth({first, closed, onAuth, theme, notice}) {
  const [privacy, setPrivacy] = useState(false);
  const [register, setRegister] = useState(first);
  const [second, setSecond] = useState(false);
  const [address, setAddress] = useState("");
  const [error,setError] = useState("");
  const [working,setWorking] = useState(false);
  const form = useRef(null);
  const panel = useArtwork();
  const title = register ? "Регистрация" : second ? "Подтвердите вход" : "Вход";

  useEffect(() => {
    document.title = title + " · Сверка";
    return () => {document.title = "Сверка · Согласование договоров";};
  }, [title]);

  function backToLogin() {
    form.current.elements.password.value = "";
    setSecond(false);
    setError("");
    requestAnimationFrame(()=>form.current?.elements.password?.focus());
  }

  function switchMode() {
    setSecond(false);
    setError("");
    setRegister(!register);
  }

  async function submit(event) {
    event.preventDefault();
    if (working) return;
    const data = Object.fromEntries(new FormData(form.current));
    const invalid = (name,message) => {
      setError(message);
      form.current.elements[name].focus();
    };
    if (register && data.name.trim().length < 2) return invalid("name","Укажите имя длиной от 2 до 80 символов.");
    if (!data.email.trim() || !form.current.elements.email.validity.valid)
      return invalid("email","Укажите адрес электронной почты.");
    if (!data.password.trim()) return invalid("password","Введите пароль.");
    if (second && !data.code.trim()) return invalid("code","Введите код из приложения или резервный код.");
    if (register && data.password.length < 8) return invalid("password","Пароль должен содержать не менее 8 символов.");
    if (register && data.password !== data.repeat) return invalid("repeat","Пароли не совпадают. Повторите пароль.");
    setWorking(true);
    setError("");
    try {
      const body = {email: data.email.trim(), password: data.password};
      if (register) body.name = data.name.trim();
      if (second) body.code = data.code.trim();
      const session = await api(register ? "auth/register" : "auth/login", "POST", body);
      if (session.mfa_required) {
        setSecond(true);
        requestAnimationFrame(()=>form.current?.elements.code?.focus());
        return;
      }
      onAuth(session.user);
    } catch (e) {
      setError(e.message);
      if (second) requestAnimationFrame(()=>form.current?.elements.code?.select());
    } finally {setWorking(false);}
  }
  return <div className="auth">
    <header className="auth-bar">
      <div className="brand"><Brand/></div>
      {theme}
    </header>
    <main className="auth-grid">
      <section ref={panel} className="auth-art" aria-label="О сервисе">
        <div className="season-landscape" aria-hidden="true"/>
        <ContractArt/>
        <h2>Проверка договоров</h2>
      </section>
      <section className="auth-right">
        <div className="auth-content">
          <h1>{title}<span className="season-scene" aria-hidden="true"/></h1>
          {!register && !second && notice && <p className="message" role="status">{notice}</p>}
          <form key={String(register)} ref={form} onSubmit={submit} onInput={() => setError("")} noValidate>
            <fieldset disabled={working}>
              {register && <Field label="Имя и фамилия" id="name" autoComplete="name" maxLength={80}
                icon={UserRound}/>}
              <div className="auth-credentials" hidden={second}>
                <Field label="Электронная почта" type="email" icon={Mail} id="email" autoComplete="username"
                  value={address} onChange={event => {setAddress(event.target.value); setSecond(false);}} autoCapitalize="none"
                  maxLength={254}/>
                <Field label="Пароль" type="password" id="password" icon={KeyRound}
                  autoComplete={register ? "new-password" : "current-password"} maxLength={128}
                  placeholder={register ? "От 8 до 128 символов" : ""}/>
              </div>
              {register && <Field label="Повторите пароль" type="password" id="repeat" maxLength={128}
                autoComplete="new-password" icon={KeyRound}/>}
              {second && <>
                <p className="auth-code-hint">Введите шестизначный код из приложения. Если телефон недоступен, используйте один из резервных кодов.</p>
                <Field label="Код из приложения или резервный код" id="code" type="text"
                  icon={ShieldCheck} autoComplete="one-time-code" autoCapitalize="none" autoCorrect="off" maxLength={40} spellCheck={false}/>
              </>}
              {error && <p className="message error" role="alert">{error}</p>}
              <button className="btn primary auth-submit" type="submit">{working ? <Busy>Подождите…</Busy> :
                <>{register ? "Создать аккаунт" : "Войти"}<ArrowRight size={19}/></>}</button>
            </fieldset>
          </form>
          {second ? <div className="auth-change">
            <button type="button" disabled={working} className="text-button" onClick={backToLogin}>Назад ко входу</button>
          </div> : !closed && <div className="auth-change">{register ? "Уже есть аккаунт?" : "Нет аккаунта?"}
            <button type="button" disabled={working} className="text-button" onClick={switchMode}>
              {register ? "Войти" : "Зарегистрироваться"}
            </button>
          </div>}
          <button type="button" className="privacy-link" onClick={()=>setPrivacy(true)}>Как хранятся данные</button>
        </div>
      </section>
    </main>
    {privacy && <Dialog title="Как хранятся данные" onClose={()=>setPrivacy(false)}>
      <div className="modal-body privacy-info">
        <p>Используйте вымышленное имя, адрес вида user@example.test и отдельный пароль. Загружайте только вымышленные договоры без персональных и конфиденциальных сведений.</p>
        <h3>Учётная запись</h3>
        <p>Для входа и разграничения доступа в зашифрованной локальной базе сохраняются имя, адрес почты, хеш пароля, роль и сведения о сеансах. Браузер хранит cookie сеанса до 12 часов. Администратор видит список сотрудников и их адреса.</p>
        <p>Для каждого сеанса сохраняются название браузера, платформа и время входа. При подключении двухфакторного входа в базе также хранятся ключ приложения и хеши резервных кодов.</p>
        <h3>Проверки</h3>
        <p>Тексты, условия сделки, результаты и действия сохраняются в локальной базе. Выход из аккаунта их не удаляет. Защита базы не распространяется на исходные файлы и скачанные отчёты. При передаче проверки согласующий получает доступ к её материалам и выгрузке отчёта.</p>
        <p>По умолчанию анализ выполняется локально. При отдельном включении внешнего режима администратор может подтвердить отправку текста договора в Disputa.</p>
      </div>
    </Dialog>}
  </div>;
}
