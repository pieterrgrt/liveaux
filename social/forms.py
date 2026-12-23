from django import forms

from .models import COMMENT_MAX, REVIEW_MAX, Comment, Report, Review

SCORE_CHOICES = [("", "No score")] + [(str(n), str(n)) for n in range(10, 0, -1)]


class NameMixin:
    """People without a name are asked for one first: reviews and comments never show an email address."""

    def add_name_field(self, user):
        self.user = user
        if not user.display_name:
            self.fields["display_name"] = forms.CharField(
                label="Your name, as others see it",
                max_length=100,
                help_text="Shown with your reviews and comments. You can change it in your settings.",
            )
            self.order_fields(["display_name"])

    def clean_display_name(self):
        name = self.cleaned_data["display_name"].strip()
        if not name:
            raise forms.ValidationError("Pick a name to show with what you write.")
        return name

    def save_name(self):
        name = self.cleaned_data.get("display_name")
        if name and not self.user.display_name:
            self.user.display_name = name
            self.user.save(update_fields=["display_name"])


class ReviewForm(NameMixin, forms.ModelForm):
    score = forms.TypedChoiceField(
        choices=SCORE_CHOICES,
        coerce=int,
        empty_value=None,
        required=False,
        help_text="1 to 10. The same score as in your library or log.",
    )

    class Meta:
        model = Review
        fields = ["score", "body", "contains_spoilers"]
        widgets = {"body": forms.Textarea(attrs={"rows": 6, "maxlength": REVIEW_MAX})}
        labels = {"body": "Your review"}
        help_texts = {"contains_spoilers": "The review is blurred until someone chooses to read it."}

    def __init__(self, *args, user, score=None, **kwargs):
        # An item page also has the library form and the comment form: ids of their own.
        kwargs.setdefault("auto_id", "review_%s")
        super().__init__(*args, **kwargs)
        self.add_name_field(user)
        if not self.is_bound:
            self.initial["score"] = score or ""
        self.order_fields(["display_name", "score", "body", "contains_spoilers"])

    def clean_body(self):
        body = self.cleaned_data["body"].strip()
        if not body:
            raise forms.ValidationError("Write a few words.")
        return body


class CommentForm(NameMixin, forms.ModelForm):
    class Meta:
        model = Comment
        fields = ["body"]
        widgets = {"body": forms.Textarea(attrs={"rows": 3, "maxlength": COMMENT_MAX})}
        labels = {"body": "Comment"}

    def __init__(self, *args, user, **kwargs):
        kwargs.setdefault("auto_id", "comment_%s")
        super().__init__(*args, **kwargs)
        self.add_name_field(user)

    def clean_body(self):
        body = self.cleaned_data["body"].strip()
        if not body:
            raise forms.ValidationError("Write something first.")
        return body


class ReportForm(forms.ModelForm):
    """Art. 16(2) DSA: why, who reports it, and that it is in good faith. The page itself says what it is about."""

    good_faith = forms.BooleanField(label="As far as I know, this report is accurate and complete, and I make it in good faith.")

    class Meta:
        model = Report
        fields = ["reason", "reporter_name", "reporter_email", "good_faith"]
        widgets = {
            "reason": forms.Textarea(attrs={"rows": 4, "maxlength": 2000}),
            "reporter_name": forms.TextInput(attrs={"autocomplete": "name"}),
            "reporter_email": forms.EmailInput(attrs={"autocomplete": "email"}),
        }
        labels = {
            "reason": "What's wrong with it?",
            "reporter_name": "Your name",
            "reporter_email": "Your email address",
        }
        help_texts = {
            "reason": "Say what it is and why you think it's illegal or breaks the terms of use.",
            "reporter_email": "Only to tell you what we decide. Never shown on liveaux.",
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["reason"].required = True
        self.without_account = not user.is_authenticated
        if self.without_account:
            # Art. 16(2)(c): nobody has to say who they are to report sexual abuse of children.
            self.fields["is_child_abuse"] = forms.BooleanField(
                label="This is about sexual abuse of children. You can leave out your name and email address.",
                required=False,
            )
            # Checked in clean(): needed, unless the box above is ticked. So not "optional" on the page.
            self.fields["reporter_name"].needed_unless = self.fields["reporter_email"].needed_unless = "is_child_abuse"
            # People don't see this field; programs that fill in every field do.
            self.fields["website"] = forms.CharField(required=False)
            self.order_fields(["reason", "is_child_abuse", "reporter_name", "reporter_email", "good_faith"])
        else:
            del self.fields["reporter_name"], self.fields["reporter_email"]

    def shown_fields(self):
        return [field for field in self.visible_fields() if field.name != "website"]

    @property
    def looks_automatic(self):
        return bool(self.cleaned_data.get("website"))

    def clean(self):
        data = super().clean()
        if self.without_account and not data.get("is_child_abuse"):
            for field, question in (("reporter_name", "Fill in your name."), ("reporter_email", "Fill in your email address.")):
                if not data.get(field) and field not in self.errors:
                    self.add_error(field, question)
        return data


class DecisionForm(forms.Form):
    """Why something is hidden. Both go to the person who wrote it (DSA art. 17)."""

    ground = forms.ChoiceField(choices=Report.Ground.choices, label="Why")
    provision = forms.CharField(
        label="Which law", required=False, max_length=200, help_text="Only for illegal content, for example § 185 StGB."
    )
    note = forms.CharField(
        label="What you saw",
        max_length=1000,
        widget=forms.Textarea(attrs={"rows": 3, "maxlength": 1000}),
        help_text="The facts, in a sentence or two, and why they break the rule. The writer gets this by email.",
    )
    reported_by_email = forms.BooleanField(
        label="Someone reported this by email", required=False, help_text="So the writer hears how we found it."
    )

    def clean(self):
        data = super().clean()
        if data.get("ground") == Report.Ground.ILLEGAL and not data.get("provision"):
            self.add_error("provision", "Name the law it breaks. The writer has to hear that.")
        return data
