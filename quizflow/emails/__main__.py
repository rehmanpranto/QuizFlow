"""Sets up and checks the templates in Resend. Reads RESEND_API_KEY from the environment or .env.

python -m quizflow.emails preview FOLDER    write the starting designs as web pages, with sample data
python -m quizflow.emails publish           create and publish the templates that are not in Resend yet
python -m quizflow.emails publish --replace [results|reports|accounts|trials]
                                            overwrite all or one, including changes made in the Resend dashboard
python -m quizflow.emails check             is the domain verified, and are the templates published?
python -m quizflow.emails test ADDRESS      send one of each with sample data
"""
import os
import sys
import time

from dotenv import load_dotenv
from jinja2 import Environment, FileSystemLoader

from . import accounts, config, reports, results, trials

VARIABLES = {"results": results.VARIABLES, "reports": reports.VARIABLES, "accounts": accounts.VARIABLES,
             "trials": trials.VARIABLES}
DOMAIN = "mail.quizflow.buzz"


def source(kind):
    """The template as Resend stores it, with its {{{VARIABLES}}} still in place."""
    pages = Environment(
        loader=FileSystemLoader(os.path.join(os.path.dirname(__file__), "source")), trim_blocks=True, lstrip_blocks=True,
        block_start_string="[%", block_end_string="%]", variable_start_string="[[", variable_end_string="]]",
        comment_start_string="[#", comment_end_string="#]")
    return pages.get_template(f"{kind}.html").render(name=config.KINDS[kind].name, site=config.site_url())


def fill(text, values):
    for name, value in values.items():
        text = text.replace("{{{" + name + "}}}", value)
    return text


def samples(kind):
    return {name: sample for name, (sample, _) in VARIABLES[kind].items()}


def _find(resend, kind):
    after = None
    while True:
        page = resend.Templates.list({"limit": 100, **({"after": after} if after else {})})
        for item in page["data"]:
            if item.get("alias") == config.KINDS[kind].alias or item["name"] == config.KINDS[kind].name:
                return item
        if not page.get("has_more") or not page["data"]:
            return None
        after = page["data"][-1]["id"]


def publish(resend, replace):
    """`replace` holds the kinds to overwrite if they are already there."""
    lines = []
    for kind, k in config.KINDS.items():
        found = _find(resend, kind)
        if found and kind not in replace:
            print(f"{k.name}: already in Resend ({found.get('status')}), left as it is")
            template = found["id"]
        else:
            data = {"name": k.name, "alias": k.alias, "from": k.sender, "subject": k.subject, "reply_to": k.sender,
                    "html": source(kind), "variables": [
                        {"key": name, "type": "string", **({"fallback_value": fallback} if fallback else {})}
                        for name, (_, fallback) in VARIABLES[kind].items()]}
            template = (resend.Templates.update({"id": found["id"], **data}) if found else resend.Templates.create(data))["id"]
            resend.Templates.publish(template)
            print(f"{k.name}: {'replaced' if found else 'created'} and published")
        lines.append(f"{k.template_env}={template}")
        time.sleep(.5)  # Resend allows 10 requests a second
    print("\nSet these where the site runs:\n" + "\n".join(lines))


def check(resend):
    domain = next((d for d in resend.Domains.list()["data"] if d["name"] == DOMAIN), None)
    print(f"{DOMAIN}: {domain['status'] if domain else 'not in this Resend account'}")
    good = bool(domain) and domain["status"] == "verified"
    for kind, k in config.KINDS.items():
        found = _find(resend, kind)
        matches = bool(found) and config.template_id(kind) in (found["id"], found.get("alias"))
        print(f"{k.name}: {found['status'] if found else 'missing'}"
              f"{'' if matches else f', and {k.template_env} is not set to it'}")
        good = good and matches and found["status"] == "published"
    return good


def send_test(resend, address):
    for kind, k in config.KINDS.items():
        sent = resend.Emails.send({
            "from": k.sender, "to": [address], "reply_to": k.sender,
            "template": {"id": config.template_id(kind) or k.alias, "variables": samples(kind)}})
        print(f"{k.name}: accepted by Resend, {sent['id']}")
        time.sleep(.5)


def main(args):
    load_dotenv(os.path.join(os.path.dirname(__file__), "..", "..", ".env"))
    command = args[0] if args else ""
    if command == "preview" and len(args) == 2:
        os.makedirs(args[1], exist_ok=True)
        for kind in config.KINDS:
            with open(os.path.join(args[1], f"{kind}.html"), "w", encoding="utf-8") as file:
                file.write(fill(source(kind), samples(kind)))
        return 0
    if command == "publish" and args[1:] and (args[1] != "--replace" or not set(args[2:]) <= set(config.KINDS)):
        command = ""  # a typing mistake must not overwrite anything
    if command not in ("publish", "check", "test") or (command == "test") != (len(args) == 2 and "@" in args[-1]):
        print(__doc__)
        return 2
    if not config.api_key():
        print("Set RESEND_API_KEY first. 'publish' and 'check' need a key with full access.")
        return 1
    import resend
    resend.api_key = config.api_key()
    try:
        if command == "publish":
            publish(resend, (args[2:] or list(config.KINDS)) if args[1:] else [])
        elif command == "check":
            return 0 if check(resend) else 1
        else:
            send_test(resend, args[1])
    except resend.exceptions.ResendError as error:
        print(f"Resend refused: {error.error_type}: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
