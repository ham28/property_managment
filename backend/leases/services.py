from hashlib import sha256
from uuid import uuid4

from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import F
from django.utils.timezone import now

from payments.services import generate_rent_dues

from .models import Lease, LeaseDocument, LeaseSignature
from .pdf import lease_pdf


class SignatureRejected(Exception):
    pass


def add_signature(lease, signer, role, image, ip):
    written = []
    try:
        with transaction.atomic():
            pending = Lease.objects.filter(pk=lease.pk, status=Lease.Status.PENDING_SIGNATURE, version=lease.version)
            if not pending.update(version=F("version")):
                raise SignatureRejected("Ce bail n’est plus en attente de signature.")

            signatures = lease.leasesignature_set.filter(version=lease.version)
            if signatures.filter(role=role).exists():
                raise SignatureRejected("Vous avez déjà signé cette version du bail.")

            signature = LeaseSignature(lease=lease, signer=signer, role=role, version=lease.version, ip=ip)
            signature.image.save(f"{uuid4().hex}.png", image, save=False)
            written.append(signature.image)
            signature.save()
            signed = list(signatures.select_related("signer").order_by("role"))
            if {entry.role for entry in signed} == set(LeaseSignature.Role.values):
                timestamp = now()
                content = lease_pdf(lease, signed, timestamp)
                document = LeaseDocument(lease=lease, version=lease.version, sha256=sha256(content).hexdigest(),
                                         generated_at=timestamp)
                document.pdf.save(f"bail-{lease.pk}-v{lease.version}-{uuid4().hex}.pdf", ContentFile(content), save=False)
                written.append(document.pdf)
                document.save()
                pending.update(status=Lease.Status.ACTIVE, activated_at=timestamp)
                if lease.renewed_from_id:
                    Lease.objects.filter(pk=lease.renewed_from_id).update(status=Lease.Status.ENDED)
                generate_rent_dues(lease)
    except Exception:
        for file in reversed(written):
            file.delete(save=False)
        raise
