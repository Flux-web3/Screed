import { LegalDraftNotice, Pending } from "@/components/LegalDraft";

export const metadata = {
  title: "Terms of use (draft)",
  description: "Terms for using SCREED — draft pending legal review.",
  robots: { index: false },
};

export default function TermsPage() {
  return (
    <article className="card stack" style={{ maxWidth: 760, margin: "0 auto" }}>
      <h1>Terms of use</h1>
      <LegalDraftNotice />

      <section>
        <h2>What SCREED does</h2>
        <p>
          SCREED helps you discover jobs published by third-party sources, compare them with your
          preferences and receive alerts. SCREED is not the employer and does not take applications:
          you apply on the original posting.
        </p>
      </section>

      <section>
        <h2>Job information</h2>
        <p>
          Listings show what their source states and name the source. Facts a source does not state,
          such as salary, are shown as unknown. Match scores are calculated from your preferences
          and the listing; they are guidance, not a prediction of an employer’s decision.
        </p>
        <Pending>
          the accuracy and availability statements, and any limitation of liability.
        </Pending>
      </section>

      <section>
        <h2>Source attribution and restrictions</h2>
        <p>
          Some sources require attribution and require that “Apply” links go to their own pages;
          SCREED follows each source’s terms, which can limit how a listing may be shown or shared.
        </p>
      </section>

      <section>
        <h2>Your account</h2>
        <p>
          Keep your password secret. You can sign out every device, export your data and delete your
          account at any time from the account page.
        </p>
        <Pending>
          minimum age, acceptable-use rules and the grounds for suspending an account.
        </Pending>
      </section>

      <section>
        <h2>Telegram</h2>
        <p>
          Alerts by Telegram are optional and need you to link your Telegram account. You can unlink
          it at any time.
        </p>
      </section>

      <section>
        <h2>Price</h2>
        <Pending>SCREED has no approved pricing; any paid features and their terms.</Pending>
      </section>

      <section>
        <h2>Changes, governing law and contact</h2>
        <Pending>
          how changes are announced, governing law and jurisdiction, and the contact address.
        </Pending>
      </section>
    </article>
  );
}
