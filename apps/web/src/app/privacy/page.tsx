import Link from "next/link";

import { LegalDraftNotice, Pending } from "@/components/LegalDraft";

export const metadata = {
  title: "Privacy notice (draft)",
  description: "How SCREED handles personal data — draft pending legal review.",
  robots: { index: false },
};

export default function PrivacyPage() {
  return (
    <article className="prose legal">
      <h1>Privacy notice</h1>
      <LegalDraftNotice />

      <section>
        <h2>Who is responsible</h2>
        <Pending>
          the legal entity operating SCREED, its contact address and any data-protection
          representative.
        </Pending>
      </section>

      <section>
        <h2>What SCREED stores about you</h2>
        <ul>
          <li>
            <strong>Account:</strong> account status and sign-in times. If you registered with
            email, also your email address and a salted Argon2id hash of your password (never the
            password itself).
          </li>
          <li>
            <strong>Sessions:</strong> a hash of each session token, its expiry and a short client
            label (for example “web” or “telegram-miniapp”). IP addresses are not stored with
            sessions.
          </li>
          <li>
            <strong>Profile and preferences:</strong> what you enter — display name, headline,
            preferred locations, job criteria, saved searches and alert settings.
          </li>
          <li>
            <strong>Career information:</strong> your experience, education, projects, languages and
            skills, and the facts read from a resume you import. The resume file itself is not kept.
            Also the resumes and cover letters you make here, and your interview preparation:
            answers, practice sessions and notes.
          </li>
          <li>
            <strong>Applications:</strong> the jobs you track, with their stage and history, notes,
            interviews, follow-ups and reminders, an offer with its pay and your decision, and any
            contact person you enter. Enter only what you need about other people.
          </li>
          <li>
            <strong>Reports:</strong> what you send when you report a job.
          </li>
          <li>
            <strong>What you do with jobs, and match results:</strong> the jobs you save, the jobs
            you open while signed in, the jobs you hide or mark as not interesting, and the scores
            SCREED calculates against your preferences.
          </li>
          <li>
            <strong>Telegram, which is how you normally sign in:</strong> your Telegram user id,
            chat id and username, the history of alerts sent to you, and for a short time a record
            of the messages the bot has handled, so that none is handled twice. If you press “Send
            PDF to my chat”, that resume or cover letter goes through Telegram and stays in your
            chat until you delete it there.
          </li>
          <li>
            <strong>Security records:</strong> sign-in, password and deletion events without
            passwords or tokens, kept for up to 365 days by default.
          </li>
        </ul>
      </section>

      <section>
        <h2>Operational records</h2>
        <p>
          Server logs record the request path, status, duration and a request id. Passwords, session
          tokens, reset links and email addresses are excluded or redacted. Rate limiting stores a
          keyed hash of your network address or account id, never the address itself, and deletes it
          within a day of expiry.
        </p>
        <Pending>log retention period at the hosting provider.</Pending>
      </section>

      <section id="cookies" aria-labelledby="h-cookies">
        <h2 id="h-cookies">Cookies and browser storage</h2>
        <p>
          SCREED sets these itself on its own site. It sets no advertising or analytics cookies.
          SCREED staff use one more sign-in cookie, which visitors never receive.
        </p>
        <ul>
          <li>
            <strong>
              <code>screed_session</code>
            </strong>{" "}
            keeps you signed in. Page scripts cannot read it. It lasts until you sign out or the
            session expires. You cannot use an account without it.
          </li>
          <li>
            <strong>
              <code>screed_tg_login</code>
            </strong>{" "}
            links this browser to a “Continue with Telegram” request while you approve it. Page
            scripts cannot read it. It expires with the request.
          </li>
          <li>
            <strong>
              <code>screed:tg-login</code>
            </strong>{" "}
            is session storage, not a cookie. It holds the confirmation word and the Telegram link
            of a sign-in in progress, so that you can go on if the page reloads. It is removed when
            the sign-in ends.
          </li>
          <li>
            <strong>
              <code>screed_theme</code>
            </strong>{" "}
            remembers that you chose the light or dark theme, so every page opens in it. It is
            optional: it is set only when you choose one of the two, and SCREED works without it. It
            holds only the word “light” or “dark”, is not linked to your account, and lasts up to
            one year in this browser; some browsers remove it sooner. Choose “Match device theme” to
            delete it. Signing out or deleting your account does not delete it.
          </li>
          <li>
            <strong>
              <code>screed:miniapp</code>
            </strong>{" "}
            is session storage, not a cookie. It notes that the page was opened inside Telegram, and
            the browser clears it when the tab closes. In the Mini App, Telegram’s own script also
            keeps its launch details in session storage.
          </li>
        </ul>
        <Pending>
          how applicable law classifies these cookies and whether consent is needed.
        </Pending>
      </section>

      <section>
        <h2>Job listings and sources</h2>
        <p>
          Job listings come from third-party sources and link to the original posting. SCREED does
          not send your personal data to job sources. When you click “Apply” you leave SCREED for
          the employer’s or source’s site, whose own policies apply. SCREED counts how often each
          job’s link is opened. The count holds no name, account or address, only a keyed hash that
          changes every day, so that visits on different days cannot be linked.
        </p>
      </section>

      <section>
        <h2>Email</h2>
        <p>
          Account email (verification, password reset, security notices) is sent only through an
          email provider configured by the operator. No provider has been chosen yet.
        </p>
        <Pending>the email provider and its location, once selected.</Pending>
      </section>

      <section>
        <h2>Retention</h2>
        <ul>
          <li>Account data: until you delete the account.</li>
          <li>Alert history: 180 days by default.</li>
          <li>Expired sessions and one-time links: removed about 7 days after expiry.</li>
          <li>Security records: 365 days by default, without a link to a deleted account.</li>
        </ul>
        <Pending>
          confirm these periods and the backup retention period of the database provider.
        </Pending>
      </section>

      <section>
        <h2>Your controls</h2>
        <ul>
          <li>
            Download everything SCREED holds about your account from{" "}
            <Link href="/account">Account → Export my data</Link> (JSON).
          </li>
          <li>Sign out on all devices at once from the account page.</li>
          <li>
            Delete your account permanently from the account page: your account, profile,
            preferences, career information, documents, applications, interview preparation, saved,
            viewed and hidden jobs, matches, Telegram link and alert history are deleted
            immediately. Copies may persist in database backups until those expire.
          </li>
        </ul>
        <Pending>
          legal basis for processing, applicable law (for example Nigeria’s NDPA), how to lodge a
          complaint, and the response time for requests.
        </Pending>
      </section>

      <section>
        <h2>Hosting and transfers</h2>
        <Pending>
          hosting providers and regions (planned: Vercel and Neon) and any cross-border transfer
          safeguards.
        </Pending>
      </section>
    </article>
  );
}
