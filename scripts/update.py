"""Refresh F1 session feed; preserve verified or date-only entries for other sports.
A successful run is a source check, not proof that all fixtures were available."""
import json
from pathlib import Path
from datetime import datetime, timezone
import requests
from bs4 import BeautifulSoup
from dateutil.parser import isoparse

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / 'data' / 'events.json'
SOURCES = {
    'F1': 'https://api.jolpi.ca/ergast/f1/2027.json?limit=100',
    'All Blacks': 'https://www.allblacks.com/team/all-blacks/fixtures',
    'Supercars': 'https://www.supercars.com/calendar',
    'SailGP': 'https://sailgp.com/',
    "America's Cup": 'https://www.americascup.com/',
}
HEADERS = {'User-Agent': 'SportsWatchNZ/1.0 (personal fixtures calendar)'}

def stamp(date, time):
    if not time:
        return None
    try:
        dt = isoparse(date + 'T' + time)
        if not dt.tzinfo:
            return None
        return dt.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')
    except (ValueError, TypeError):
        return None

def event(sport, title, date, source, kind='Event', start=None):
    return dict(sport=sport,title=title,date=date,source=source,kind=kind,
                status=('Published time' if start else 'Date-only; time TBC'),start=start)

def f1():
    response=requests.get(SOURCES['F1'],headers=HEADERS,timeout=20)
    response.raise_for_status()
    races=response.json()['MRData']['RaceTable']['Races']
    if not races:
        raise ValueError('No 2027 races yet in data feed')
    result=[]
    sessions=[('FirstPractice','FP1'),('SecondPractice','FP2'),
              ('ThirdPractice','FP3'),('SprintQualifying','Sprint qualifying'),
              ('Sprint','Sprint'),('Qualifying','Qualifying')]
    for r in races:
        url=r.get('url',SOURCES['F1'])
        for key,title in sessions:
            session=r.get(key)
            if session:
                result.append(event('F1',r['raceName']+' — '+title,
                    session['date'],url,title,stamp(session['date'],session.get('time'))))
        result.append(event('F1',r['raceName']+' — Grand Prix',
            r['date'],url,'Race',stamp(r['date'],r.get('time'))))
    return result

def walk(node):
    if isinstance(node,list):
        for v in node: yield from walk(v)
    elif isinstance(node,dict):
        kind=node.get('@type',[])
        types=[kind] if isinstance(kind,str) else kind
        if 'Event' in types or 'SportsEvent' in types:
            yield node
        for v in node.values():
            yield from walk(v)

def official_events(sport):
    res=requests.get(SOURCES[sport],headers=HEADERS,timeout=20)
    res.raise_for_status()
    soup=BeautifulSoup(res.text,'html.parser')
    found=[]
    for tag in soup.select('script[type="application/ld+json"]'):
        try: obj=json.loads(tag.string or tag.get_text())
        except (ValueError,TypeError): continue
        for e in walk(obj):
            name=e.get('name')
            date=e.get('startDate')
            if not isinstance(name,str) or not isinstance(date,str) or not date.startswith(('2027-', '2028-')):
                continue
            day=date[:10]
            try: datetime.strptime(day,'%Y-%m-%d')
            except ValueError: continue
            # Restrict results to sports-specific names, to avoid unrelated events.
            import re
            patterns={
              'All Blacks':r'all blacks|new zealand|rugby|test',
              'Supercars':r'supercars|bathurst|super 440|super sprint|adelaide|race',
              'SailGP':r'sailgp|sail grand prix',
              "America's Cup":r"america.s cup|louis vuitton|challenger|preliminary|regatta"
            }
            if not re.search(patterns[sport],name,re.I):continue
            timestamp=None
            if 'T' in date:
                try:
                    parsed=isoparse(date)
                    if parsed.tzinfo:
                        timestamp=parsed.astimezone(timezone.utc).isoformat().replace('+00:00','Z')
                except ValueError: pass
            found.append(event(sport,name,day,SOURCES[sport],start=timestamp))
    return found

def main():
    existing=json.loads(FILE.read_text(encoding='utf8'))
    events=existing.get('events',[])
    health={}
    try:
        new=f1()
        events=[e for e in events if e['sport']!='F1'] + new
        health['F1']=f'{len(new)} schedule entries refreshed'
    except Exception as ex:
        health['F1']='Retained previous entries; feed unavailable: '+str(ex)[:100]
    for sport in ('All Blacks','Supercars','SailGP',"America's Cup"):
        try:
            found=official_events(sport)
            # Keep seed dates until a COMPLETE feed is available; structured data might
            # contain just one event, so supplement instead of replacing.
            if found:
                events+=found
                health[sport]=f'{len(found)} structured events found; seed retained'
            else:
                health[sport]='No suitable structured events; seed retained'
        except Exception as ex:
            health[sport]='Official site check failed; seed retained: '+str(ex)[:80]
    unique={}
    for e in events:
        key=(e['sport'],e['title'].strip().lower(),e['date'])
        if key not in unique or (e.get('start') and not unique[key].get('start')):
            unique[key]=e
    entries=sorted(unique.values(),key=lambda e:(e.get('start') or e['date'],e['sport'],e['title']))
    existing.update(events=entries,lastChecked=datetime.now(timezone.utc).isoformat(),
                    timeZone='Pacific/Auckland',health=health,sources=SOURCES)
    FILE.write_text(json.dumps(existing,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(f'SportsWatch updated: {len(entries)} entries. Health: {health}')
if __name__=='__main__':
    main()
