"""Offline regression. The only XML inputs to Saxon are generated here."""
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
import json, sys, subprocess
import lxml.etree as E
from saxonche import PySaxonProcessor
import sources as src

base=src.inputs()
out=Path('observed')
out.mkdir(exist_ok=True)
products=[['p','17.476636',{2:'1.223365'}],['p','6.302521',{1:'1.197479'}],
          ['p','19.345794',{2:'1.354206'}],['p','16.915888',{2:'1.184112'}]]
# ID 2 is 7%, ID 1 is 19%. Preserve row insertion order.
a,b='0.262669','0.075185'
fixtures={
 'whole':['69.49',products+[['s','4.145981',{2:a,1:b}]]],
 'reverse':['69.49',products+[['s','4.145981',{1:b,2:a}]]],
 'split':['69.49',products+[['s','3.75',{2:a}],['s','0.40',{1:b}]]],
 # Fresh gross inputs 12.09, 13.22, 14.13, 12.76. Same totals as #1790.
 'single':['52.20',[['p','11.299065',{2:'0.790935'}],['p','12.355140',{2:'0.864860'}],
                    ['p','13.205607',{2:'0.924393'}],['s','11.925234',{2:'0.834766'}]]]
}
def export(directory):
    return json.loads(subprocess.check_output([sys.argv[1] if len(sys.argv)>1 else 'php',
        '-n','export.php',str(directory)],input=json.dumps(fixtures).encode()))

stock=export(base)
# Controlled variants in scratch copies only. Keep all original monetary plumbing.
edits=[
 ('AbstractHandler','$ex_base * $rate / 100',"$g['total_tax']"),
 ('ApplicableHeaderTradeSettlementHandler','$basis_raw * $percent / 100',"$item['total_tax']"),
 ('TaxTotalHandler','$taxable_raw * $item_tax_percentage / 100',"$item['total_tax']")]
with TemporaryDirectory(dir=out) as td:
    tmp=Path(td)
    for f in base.glob('*.php'):
        if f.name in src.files: (tmp/f.name).write_bytes(f.read_bytes())
    for i,(name,old,new) in enumerate(edits):
        f=tmp/(name+'.php')
        before=f.read_text()
        needle='wc_round_tax_total( '+old+' )'
        if before.count(needle)!=1: raise ValueError(name)
        f.write_text(before.replace(needle,'wc_round_tax_total( '+new+' )'))
        if i==1: partial=export(tmp)
    raw=export(tmp)
    # Only for the subtotal-off, positive fixtures. Round before accumulating.
    f=tmp/'AbstractHandler.php'
    old='$item_tax += (float) $tax_amt;'
    if f.read_text().count(old)!=1: raise ValueError(old)
    f.write_text(f.read_text().replace(old,'$item_tax += wc_round_tax_total( $tax_amt );'))
    rows=export(tmp)
    (tmp/'TaxTotalHandler.php').write_bytes((base/'TaxTotalHandler.php').read_bytes())
    partial_rows=export(tmp)

u='urn:oasis:names:specification:ubl:schema:xsd:'
c='urn:un:unece:uncefact:data:standard:'
ns={'ubl':u+'Invoice-2','cac':u+'CommonAggregateComponents-2','cbc':u+'CommonBasicComponents-2',
    'rsm':c+'CrossIndustryInvoice:100','ram':c+'ReusableAggregateBusinessInformationEntity:100',
    'udt':c+'UnqualifiedDataType:100'}
def tag(name):
    k,n=name.split(':')
    return E.QName(ns[k],n)
def add(parent,name,v=None,**attrs):
    el=E.SubElement(parent,tag(name),**attrs)
    if v is not None: el.text=str(v)
    return el
def emit(parent,nodes):
    for node in nodes:
        el=add(parent,node['name'],**node.get('attributes',{}))
        v=node['value']
        if isinstance(v,list): emit(el,v)
        else: el.text=str(v)
def scheme(el):
    add(add(el,'cac:TaxScheme'),'cbc:ID','VAT')
def ubl(data):
    x=E.Element(tag('ubl:Invoice'),nsmap={None:ns['ubl'],'cac':ns['cac'],'cbc':ns['cbc']})
    add(x,'cbc:CustomizationID','urn:cen.eu:en16931:2017')
    add(x,'cbc:ID','SYNTHETIC-ONLY')
    add(x,'cbc:IssueDate','2026-12-01')
    add(x,'cbc:InvoiceTypeCode','380')
    add(x,'cbc:DocumentCurrencyCode','EUR')
    for side in ['Supplier','Customer']:
        p=add(add(x,'cac:Accounting'+side+'Party'),'cac:Party')
        add(add(add(p,'cac:PostalAddress'),'cac:Country'),'cbc:IdentificationCode','DE')
        if side=='Supplier':
            tax=add(p,'cac:PartyTaxScheme')
            add(tax,'cbc:CompanyID','DETESTONLY')
            scheme(tax)
        add(add(p,'cac:PartyLegalEntity'),'cbc:RegistrationName','Fictional '+side)
    emit(x,data['ubl'])
    for i,(net,rate,*_) in enumerate(data['lines'],1):
        line=add(x,'cac:InvoiceLine')
        add(line,'cbc:ID',i)
        add(line,'cbc:InvoicedQuantity',1,unitCode='C62')
        add(line,'cbc:LineExtensionAmount',net,currencyID='EUR')
        item=add(line,'cac:Item')
        add(item,'cbc:Name','Test line '+str(i))
        tax=add(item,'cac:ClassifiedTaxCategory')
        add(tax,'cbc:ID','S')
        add(tax,'cbc:Percent',rate)
        scheme(tax)
        add(add(line,'cac:Price'),'cbc:PriceAmount',net,currencyID='EUR')
    return x
def cii(data):
    x=E.Element(tag('rsm:CrossIndustryInvoice'),nsmap={k:ns[k] for k in ['rsm','ram','udt']})
    add(add(add(x,'rsm:ExchangedDocumentContext'),'ram:GuidelineSpecifiedDocumentContextParameter'),
        'ram:ID','urn:cen.eu:en16931:2017')
    doc=add(x,'rsm:ExchangedDocument')
    add(doc,'ram:ID','SYNTHETIC-ONLY')
    add(doc,'ram:TypeCode',380)
    add(add(doc,'ram:IssueDateTime'),'udt:DateTimeString','20261201',format='102')
    t=add(x,'rsm:SupplyChainTradeTransaction')
    for i,(net,rate,*_) in enumerate(data['lines'],1):
        line=add(t,'ram:IncludedSupplyChainTradeLineItem')
        add(add(line,'ram:AssociatedDocumentLineDocument'),'ram:LineID',i)
        add(add(line,'ram:SpecifiedTradeProduct'),'ram:Name','Test line '+str(i))
        add(add(add(line,'ram:SpecifiedLineTradeAgreement'),'ram:NetPriceProductTradePrice'),'ram:ChargeAmount',net)
        add(add(line,'ram:SpecifiedLineTradeDelivery'),'ram:BilledQuantity',1,unitCode='C62')
        st=add(line,'ram:SpecifiedLineTradeSettlement')
        tax=add(st,'ram:ApplicableTradeTax')
        add(tax,'ram:TypeCode','VAT')
        add(tax,'ram:CategoryCode','S')
        add(tax,'ram:RateApplicablePercent',rate)
        add(add(st,'ram:SpecifiedTradeSettlementLineMonetarySummation'),'ram:LineTotalAmount',net)
    ag=add(t,'ram:ApplicableHeaderTradeAgreement')
    for side in ['Seller','Buyer']:
        p=add(ag,'ram:'+side+'TradeParty')
        add(p,'ram:Name','Fictional '+side)
        add(add(p,'ram:PostalTradeAddress'),'ram:CountryID','DE')
        if side=='Seller':
            add(add(p,'ram:SpecifiedTaxRegistration'),'ram:ID','DETESTONLY',schemeID='VA')
    add(t,'ram:ApplicableHeaderTradeDelivery')
    st=add(t,'ram:ApplicableHeaderTradeSettlement')
    add(st,'ram:InvoiceCurrencyCode','EUR')
    emit(st,data['cii'])
    return x

# Each tuple specifies the observed exporter and, optionally, a controlled XML mutation.
cases={
 'whole':stock['whole'],'whole_raw':raw['whole'],'reverse_raw':raw['reverse'],
 'split_partial':partial_rows['split'],'split':stock['split'],'split_raw':raw['split'],'split_source':rows['split'],'whole_rows':rows['whole'],
 'inside':stock['split'],'boundary':stock['split'],
 'single':stock['single'],'single_raw':raw['single'],'partial':partial['single'],
 'stale_detail':stock['single'],'single_source':rows['single'],'partial_rows':partial_rows['single']}
def fields(x,s):
    if s=='ubl':
        sub=x.findall('cac:TaxTotal/cac:TaxSubtotal',ns)
        return ([z.find('cbc:TaxAmount',ns) for z in sub],x.find('cac:TaxTotal/cbc:TaxAmount',ns),
                x.find('cac:LegalMonetaryTotal/cbc:TaxInclusiveAmount',ns),
                x.find('cac:LegalMonetaryTotal/cbc:PayableRoundingAmount',ns))
    st=x.find('rsm:SupplyChainTradeTransaction/ram:ApplicableHeaderTradeSettlement',ns)
    m=st.find('ram:SpecifiedTradeSettlementHeaderMonetarySummation',ns)
    return (st.findall('ram:ApplicableTradeTax/ram:CalculatedAmount',ns),
            m.find('ram:TaxTotalAmount',ns),m.find('ram:GrandTotalAmount',ns),m.find('ram:RoundingAmount',ns))
def mutate(name,parts,vat,gross,rnd):
    if name in ['inside','boundary']:
        # Keep sum 5.29. Move 7% to exactly 0.99 or 1.00 below XPath's 4.03.
        parts[0].text,parts[1].text={'inside':('3.04','2.25'),
                                     'boundary':('3.03','2.26')}[name]
    if name=='stale_detail':
        vat.text,gross.text='3.40','52.20'
        rnd.getparent().remove(rnd)


schema_paths={'ubl':'xsd/maindoc/UBL-Invoice-2.1.xsd',
              'cii':'external/schemas/d16b/data/standard/CrossIndustryInvoice_100pD16B.xsd'}
results={}
with PySaxonProcessor(license=False) as proc:
    engine=proc.version
    for s,build in [('ubl',ubl),('cii',cii)]:
        schema=E.XMLSchema(E.parse(str(base/schema_paths[s]),E.XMLParser(no_network=True)))
        exe=proc.new_xslt30_processor().compile_stylesheet(stylesheet_file=str(base/(s+'.xslt')))
        for name,data in cases.items():
            root=build(data)
            mutate(name,*fields(root,s))
            parts,vat,gross,rnd=fields(root,s)
            xml=E.tostring(root,encoding='UTF-8',xml_declaration=True,pretty_print=True)
            file=out/(name+'.'+s+'.xml')
            file.write_bytes(xml)
            schema.assertValid(E.fromstring(xml))
            svrl=exe.transform_to_string(source_file=str(file))
            file.with_suffix('.svrl').write_text(svrl)
            report=E.fromstring(svrl.encode())
            if report.tag!='{http://purl.oclc.org/dsdl/svrl}schematron-output' or not report.findall('.//{*}fired-rule'):
                raise ValueError('Missing SVRL coverage')
            errors=[{k:f.get(k) for k in ('id','flag','location')} for f in report.findall('.//{*}failed-assert')]
            print(s,name,[p.text for p in parts],vat.text,gross.text,rnd.text if rnd is not None else '0',
                  [e['id'] for e in errors])
            results[s+'.'+name]=dict(sha256=src.digest(xml),vat_by_rate=[p.text for p in parts],
                vat=vat.text,gross=gross.text,rounding=rnd.text if rnd is not None else None,errors=errors)


# Fixed external expectations, in cents. No reimplementation of validation logic.
def cents(value):
    n=D(str(value or 0))*100
    if n!=int(n): raise ValueError(value)
    return int(n)
def check(actual,expected,label):
    if actual!=expected: raise AssertionError((label,actual,expected))

# rate amounts, VAT total, gross, rounding (None means absent)
expected={
 'whole':([405,120],525,6945,4),
 'whole_raw':([410,120],530,6950,-1),
 'reverse_raw':([376,154],530,6950,-1),
 'whole_rows':([409,120],529,6949,None),
 'split':([402,127],529,6949,None),
 'split_source':([401,128],529,6949,None),
 'inside':([304,225],529,6949,None),
 'boundary':([303,226],529,6949,None),
 'single':([342],342,5222,-2),
 'single_raw':([341],341,5221,-1),
 'partial':([342],342,5221,-1),
 'partial_rows':([342],342,5220,None),
 'stale_detail':([342],340,5220,None),
 'single_source':([340],340,5220,None)}
expected['split_partial']=expected['split_raw']=expected['split']
check(set(expected),set(cases),'coverage')
def path_of(loc):
    import re
    return re.sub(r"\[namespace-uri\(\)='[^']+'\]","",loc).replace('*:','')
ubl_root='/Invoice[1]'
cii_header='/CrossIndustryInvoice[1]/SupplyChainTradeTransaction[1]/ApplicableHeaderTradeSettlement[1]'
sub=ubl_root+'/TaxTotal[1]/TaxSubtotal[1]'
scopes={
 'ubl.boundary':{'BR-CO-17':sub,'BR-S-09':sub+'/TaxCategory[1]'},
 'cii.boundary':{'BR-S-09':cii_header+'/ApplicableTradeTax[1]/CategoryCode[1]'},
 'ubl.partial':{'BR-CO-15':ubl_root},'ubl.partial_rows':{'BR-CO-15':ubl_root},
 'ubl.stale_detail':{'BR-CO-14':ubl_root+'/TaxTotal[1]'},
 'cii.stale_detail':{'BR-CO-14':cii_header+'/SpecifiedTradeSettlementHeaderMonetarySummation[1]/TaxTotalAmount[1]'}}
for key,r in results.items():
    syntax,name=key.split('.')
    want=expected[name]
    if syntax=='cii' and name in ('partial','partial_rows'):
        want=expected['single_raw' if name=='partial' else 'single_source']
    if key=='cii.split_partial': want=expected['split_source']
    amounts=list(map(cents,r['vat_by_rate']))
    check((amounts,cents(r['vat']),cents(r['gross']),None if r['rounding'] is None else cents(r['rounding'])),want,key)
    check(sorted((e['id'],e['flag'],path_of(e['location'])) for e in r['errors']),
          sorted((i,'fatal',loc) for i,loc in scopes.get(key,{}).items()),key)
    root=E.parse(str(out/(name+'.'+syntax+'.xml')))
    if syntax=='ubl':
        nodes=root.findall('cac:TaxTotal/cac:TaxSubtotal',ns)
        paths=['cac:TaxCategory/cbc:Percent','cbc:TaxableAmount']
        totals=root.find('cac:LegalMonetaryTotal',ns)
        pay=['cbc:PrepaidAmount','cbc:PayableAmount']
    else:
        st=root.find('rsm:SupplyChainTradeTransaction/ram:ApplicableHeaderTradeSettlement',ns)
        nodes=st.findall('ram:ApplicableTradeTax',ns)
        paths=['ram:RateApplicablePercent','ram:BasisAmount']
        totals=st.find('ram:SpecifiedTradeSettlementHeaderMonetarySummation',ns)
        pay=['ram:TotalPrepaidAmount','ram:DuePayableAmount']
    read=lambda node,p: node.find(p,ns).text
    bases=[(D(read(n,paths[0])),cents(read(n,paths[1]))) for n in nodes]
    one=len(want[0])==1
    check(bases,[(7,4880)] if one else [(7,5375),(19,1045)] if name=='reverse_raw'
          else [(7,5790),(19,630)] if name.startswith('whole') else [(7,5750),(19,670)],key)
    check([cents(read(totals,p)) for p in pay],[5220 if one else 6949,0],key)
    target=[340] if one else [401,128]
    r.update(delta_cents=[x-y for x,y in zip(amounts,target)],source_vat_match=amounts==target,
             xsd='pass',schematron='fail' if r['errors'] else 'pass')
for s in ('ubl','cii'):
    reference='split' if s=='ubl' else 'split_source'
    check(results[s+'.split_partial']['sha256'],results[s+'.'+reference]['sha256'],s+' partial split')
    check(results[s+'.split']['sha256'],results[s+'.split_raw']['sha256'],s+' identical split')
    check(results[s+'.split_source']['source_vat_match'],True,s)
    check(results[s+'.single_source']['source_vat_match'],True,s)
check([sum(cents(line[3]) for line in stock[n]['lines']) for n in fixtures],[529,529,529,340],'Woo item totals')
evidence=dict(engine=engine,lxml=E.LXML_VERSION,libxml=E.LIBXML_VERSION,
    php=subprocess.check_output([sys.argv[1] if len(sys.argv)>1 else 'php','-n','-r','echo PHP_VERSION;']).decode(),
    pins=src.pins,inputs=src.hashes,paths=src.files,release='validation-1.3.17',
    fixture_settings='EUR, tax inclusive, two decimals, half down tax, round at subtotal off, fully prepaid',
    rate_order=[7,19],reference_cents=dict(mixed=[401,128],single=[340]),
    line_fields=['net_2dp','rate','get_taxes_total','get_total_tax'],
    stock={k:{'lines':v['lines'],'groups':v['groups']} for k,v in stock.items()},
    results=results)
(out/'evidence.json').write_text(json.dumps(evidence,indent=2)+'\n')
print(engine,'verified',len(results),'documents')
