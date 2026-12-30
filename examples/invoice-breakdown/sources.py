"""Fetch only when invoked directly. Importing this module performs no network I/O."""
from pathlib import Path
import hashlib, subprocess, zipfile, json

CE='ConnectingEurope/eInvoicing-EN16931'
WP='wpovernight/woocommerce-pdf-invoices-packing-slips'
WC='woocommerce/woocommerce'
pins={CE:'d0dea7300c2ad60d50af4a4f31e122fdbf7c0ed3',
      WP:'dff4490264d440ec326dfc5f02f83415dbc24ec5',
      WC:'1a45846da638c3de37a684554d5331a704df73e1'}
oasis='https://docs.oasis-open.org/ubl/os-UBL-2.1/UBL-2.1.zip'
files={'oasis.zip':oasis,'cii.jar':'https://repo.maven.apache.org/maven2/com/helger/cii/ph-cii-d16b/10.1.0/ph-cii-d16b-10.1.0.jar'}
for s in ('ubl','cii'):
    files[s+'.xslt']=(CE,f'{s}/xslt/EN16931-{s.upper()}-validation.xslt')
for f in ('Interfaces/HandlerInterface','Abstracts/AbstractHandler',
          'Syntaxes/Ubl/Abstracts/AbstractUblHandler','Syntaxes/Cii/Abstracts/AbstractCiiHandler',
          'Syntaxes/Ubl/Handlers/TaxTotalHandler','Syntaxes/Ubl/Handlers/LegalMonetaryTotalHandler',
          'Syntaxes/Cii/Handlers/SupplyChainTradeTransaction/ApplicableHeaderTradeSettlementHandler'):
    files[Path(f).name+'.php']=(WP,'edi/'+f+'.php')
for f in ('includes/class-wc-order-item-product','includes/class-wc-order-item-shipping',
          'includes/wc-formatting-functions','src/Utilities/NumberUtil'):
    files[Path(f).name+'.php']=(WC,'plugins/woocommerce/'+f+'.php')

def digest(data):
    return hashlib.sha256(data).hexdigest()

def inputs(fetch=False):
    dest=Path('inputs')
    dest.mkdir(exist_ok=True)
    for name,ref in files.items():
        target=dest/name
        if not target.exists() and fetch:
            if isinstance(ref,str):
                cmd=['curl','-fsSL',ref]
            else:
                repo,path=ref
                cmd=['gh','api',f'repos/{repo}/contents/{path}?ref={pins[repo]}',
                     '-H','Accept: application/vnd.github.raw+json']
            data=subprocess.check_output(cmd,stderr=subprocess.DEVNULL)
            if digest(data)!=hashes[name]: raise ValueError(name)
            target.write_bytes(data)
        if digest(target.read_bytes())!=hashes[name]: raise ValueError(name)
    with zipfile.ZipFile(dest/'oasis.zip') as z:
        for n in z.namelist():
            if (n.startswith('xsd/common/') and n.endswith('.xsd')) or n=='xsd/maindoc/UBL-Invoice-2.1.xsd':
                z.extract(n,dest)
    with zipfile.ZipFile(dest/'cii.jar') as z:
        for n in z.namelist():
            if n.startswith('external/schemas/d16b/') and n.endswith('.xsd'):
                z.extract(n,dest)
    return dest
hashes = {
    "cii.jar": "96de61ced70a5ceb1bcc97dc54f5bb102c3527d7bc27abd1e6a507ed6ade64d5",
    "oasis.zip": "60b80d76394a8a2add90723ecb8e0e2e9d826775de9749df37a72d60703f86ed",
    "ubl.xslt": "60341f616c6e716dd43a1c5270d26bb2e532e4fe56b073162cca7477780993b6",
    "cii.xslt": "0757f07909938b1b297b8356ab7b66406c89f1b342325385d6a2def998c817f0",
    "HandlerInterface.php": "9dc17b09b20aa95c14c212a65be15c00fa47213383992ac756474931ea8b6e66",
    "AbstractHandler.php": "3c84428479101f5dfba390dfb03aa9a8bc116ece0f9483eb9e785169111c270e",
    "AbstractUblHandler.php": "4ebe2370d637ada886c96f6af7e8a7ef72965eee9a36e4caae903136febd7e66",
    "AbstractCiiHandler.php": "d3c5e4efaa0cf9d8a86c5f4d1ca2788fba2220e0e7a44ecc7cfaff9484baff70",
    "TaxTotalHandler.php": "470ce38bcb69218e914c042f03965622e3d67bdd4feaec35ce87f6fc30e9b67c",
    "LegalMonetaryTotalHandler.php": "3abf549bd8c29ec746d79c982e7e04925fcad928249ee33344b7575f1b4fbad1",
    "ApplicableHeaderTradeSettlementHandler.php": "27282b61ecdf8ccbbe0c30013b7ad2e683841a7afb6f2209290e7696ccf352cb",
    "class-wc-order-item-product.php": "e4ae0e6aea2bbe98e1ae250f60a1241c11afe3bb44588ba0b467a6e003f154fe",
    "class-wc-order-item-shipping.php": "b5a6f9d062690f255fd5cb8cd9dd7e103b18d793f467f922a8699a9f712a6e5c",
    "wc-formatting-functions.php": "008afbde72310baa7348f2174b9ce7c7ae6325116786046f6a27bd4748111365",
    "NumberUtil.php": "238df72809f8bb8d05cc4f0e68b2b6267e4df529ada2608d1deb34f833806024"
}
if __name__=='__main__': inputs(True)
