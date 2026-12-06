# Your account

## Deleting your account

Preferences, under Account, has "Delete account". Type the email address the
account signs in with to confirm. An account with a password also asks for
the password. An account that signs in only through a provider (Google,
another single sign-on, or the proxy in front of the instance) has no
password to give, so it must have signed in recently: if it has not, sign
out, sign in again and delete it straight away. How recent is the
instance's `account_deletion_sign_in_minutes` setting, 15 minutes unless the
administrator changed it.

The moment you confirm, the account stops working: every browser and the
browser extension are signed out, and nobody can sign in to it again. The
instance then removes everything that is yours in the background, usually
within minutes:

- your board, its notes, statuses and history, and your filters, saved
  views, sources and source groups;
- your applications, the answers drafted for them and your answer bank,
  your resumes and every upload of them, and what you told it about your
  background;
- your mail as the instance read it, the Gmail or IMAP connection and its
  stored credentials, and your own model key;
- your sessions and access tokens;
- the reports you made about postings, and your recommendations.

After that, the files your resume uploads stored are deleted from the
instance's storage, and Google is asked to revoke the Gmail access you
granted. You can also revoke it yourself at any time from your Google
account's security settings.

What stays, because it was never only yours:

- postings, job boards and sources, which everyone on the instance shares;
- the cost of model calls already made for you, kept with your account
  removed from it, so the instance's weekly spending limit and its spending
  history stay correct;
- a public list you sponsored, which moves to an administrator.

The instance records that an account was deleted, when, and by whom, by
account number only: not your address, name or anything else of yours.

Deleting cannot be undone. Once the background removal has finished, signing
in again, through a provider or the proxy that let you in before, creates a
new, empty account if the instance lets new people in.

The only administrator of an instance cannot delete their account. Make
someone else an administrator first.

## Deleting someone else's account

An administrator deletes a person from that person's page under Admin,
Users. It removes the same things; the page shows the account as being
deleted until the worker has finished, and the record names the
administrator who did it. An administrator deletes their own account from
their own preferences, as anyone does. The API is `DELETE /v1/admin/users/{user_id}`;
see [Self-hosting](self-hosting.md#deleting-a-person).
