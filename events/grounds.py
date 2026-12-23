from django.db import models


class Ground(models.TextChoices):
    """Why something is hidden or not published. The numbers are those of the terms of use (/terms/).

    The label goes to the person who wrote it (DSA art. 17), so change both together.
    """

    ILLEGAL = "illegal", "Illegal content (terms 4.1)"
    TERRORIST = "terrorist", "Terrorist content (terms 4.2)"
    HARASSMENT = "harassment", "Harassment (terms 4.3)"
    PRIVATE_DATA = "private_data", "Other people's private data (terms 4.4)"
    PRETENDING = "pretending", "Pretending (terms 4.5)"
    NOT_YOURS = "not_yours", "Reviews that aren't yours (terms 4.6)"
    SPAM = "spam", "Spam (terms 4.7)"
    EDITORIAL = "editorial", "Not something we list (terms 5)"
