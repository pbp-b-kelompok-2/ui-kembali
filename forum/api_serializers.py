from rest_framework import serializers

from .models import Comment, ForumAttachment, ForumPost


class ForumPostSerializer(serializers.ModelSerializer):
    author = serializers.CharField(source="author.username", read_only=True)
    like_count = serializers.SerializerMethodField()
    comment_count = serializers.SerializerMethodField()
    is_liked = serializers.SerializerMethodField()
    is_saved = serializers.SerializerMethodField()
    attachments = serializers.SerializerMethodField()
    uploaded_attachments = serializers.ListField(
        child=serializers.FileField(),
        write_only=True,
        required=False,
    )

    class Meta:
        model = ForumPost
        fields = (
            "id", "title", "content", "category", "author", "created_at",
            "updated_at", "like_count", "comment_count", "is_liked", "is_saved",
            "attachments", "uploaded_attachments",
        )
        read_only_fields = ("id", "author", "created_at", "updated_at")

    def get_like_count(self, obj):
        return obj.liked_by.count()

    def get_comment_count(self, obj):
        return obj.comments.count()

    def get_is_liked(self, obj):
        user = self.context["request"].user
        return user.is_authenticated and obj.liked_by.filter(pk=user.pk).exists()

    def get_is_saved(self, obj):
        user = self.context["request"].user
        return user.is_authenticated and obj.saved_by.filter(pk=user.pk).exists()

    def get_attachments(self, obj):
        attachments = []
        if obj.attachment:
            attachments.append(self._attachment_data(obj.attachment, "legacy"))
        for attachment in obj.attachments.all():
            attachments.append(
                self._attachment_data(attachment.file, str(attachment.pk))
            )
        return attachments

    def create(self, validated_data):
        uploads = validated_data.pop("uploaded_attachments", [])
        post = super().create(validated_data)
        for upload in uploads:
            ForumAttachment.objects.create(post=post, file=upload)
        return post

    def update(self, instance, validated_data):
        uploads = validated_data.pop("uploaded_attachments", [])
        post = super().update(instance, validated_data)
        for upload in uploads:
            ForumAttachment.objects.create(post=post, file=upload)
        return post

    def _attachment_data(self, file_field, key):
        name = file_field.name.rsplit("/", 1)[-1]
        extension = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        url = file_field.url
        request = self.context.get("request")
        if request is not None:
            url = request.build_absolute_uri(url)
        return {
            "key": key,
            "url": url,
            "name": name,
            "extension": extension.upper(),
            "is_image": extension in {
                "jpg", "jpeg", "png", "gif", "webp", "bmp", "svg", "avif"
            },
        }


class ForumCommentSerializer(serializers.ModelSerializer):
    author = serializers.CharField(source="author.username", read_only=True)
    like_count = serializers.SerializerMethodField()

    class Meta:
        model = Comment
        fields = ("id", "post", "parent", "content", "author", "created_at", "like_count")
        read_only_fields = ("id", "author", "created_at")

    def get_like_count(self, obj):
        return obj.liked_by.count()

    def validate_parent(self, parent):
        post_id = self.initial_data.get(
            "post", self.instance.post_id if self.instance is not None else None
        )
        if parent and str(parent.post_id) != str(post_id):
            raise serializers.ValidationError("Balasan harus berada di posting yang sama.")
        return parent
